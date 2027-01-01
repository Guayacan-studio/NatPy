#include "validate.h"

#include <algorithm>
#include <functional>
#include <map>
#include <set>

#include "../codegen/type_mapping.h"

namespace natpy::sema {

using natpy::diagnostics::Diagnostic;
using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::Stage;
using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::frontend::ClassDecl;
using natpy::frontend::Field;
using natpy::frontend::FunctionSig;
using natpy::frontend::TypeParamInfo;
using natpy::diagnostics::SourceSpan;
using natpy::frontend::is_none_literal;
using natpy::frontend::ModuleOutline;
using natpy::frontend::Param;
using natpy::frontend::TypeExpr;

namespace {

std::optional<std::string> simple_name_of(TypeExpr expr) {
    if (expr->kind() == "Name") return expr->string_field("id");
    if (expr->kind() == "Attribute") return expr->string_field("attr");
    return std::nullopt;
}

// Rule: `@dataclass(init=False)` on a `@value_type` class is only meaningful
// when the class supplies its own `def __init__(self, ...)` -- that user
// constructor replaces the suppressed mechanical field constructor
// (value-vs-reference.md §2a). `init=False` with no `__init__` would leave
// the struct with no constructor at all, so it is a compile error.
void check_value_type_init_false(const ModuleOutline& outline, DiagnosticSink& diagnostics) {
    for (const ClassDecl& cls : outline.classes) {
        if (!cls.is_value_type || cls.dataclass.init) continue;
        bool has_init = false;
        for (const FunctionSig& method : cls.methods) {
            if (method.name == "__init__") has_init = true;
        }
        if (!has_init) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "value type '" + cls.name +
                    "' is declared @dataclass(init=False) but does not define its own __init__; "
                    "init=False suppresses the generated field constructor, so the class must "
                    "provide a `def __init__(self, ...)` (value-vs-reference.md §2a)",
                cls.span);
        }
    }
}

// Rule: a `@value_type` class is frozen -- it has no setters -- so a
// `@property` on one may only be a getter. A `@<name>.setter` or
// `@<name>.deleter` on a `@value_type` is a compile error, mirroring the
// reference-class getter-only write/delete diagnostics
// (classes-inheritance.md §7).
void check_value_type_property_getter_only(const ModuleOutline& outline, DiagnosticSink& diagnostics) {
    for (const ClassDecl& cls : outline.classes) {
        if (!cls.is_value_type) continue;
        for (const FunctionSig& method : cls.methods) {
            if (method.property_kind == natpy::frontend::PropertyKind::Setter) {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Resolve,
                    "value type '" + cls.name + "' cannot have a @property setter -- a @value_type is "
                    "frozen (no setter); a @property on a value type may only be a getter "
                    "(classes-inheritance.md §7)",
                    method.span);
            } else if (method.property_kind == natpy::frontend::PropertyKind::Deleter) {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Resolve,
                    "value type '" + cls.name + "' cannot have a @property deleter -- a @value_type is "
                    "frozen (no deleter); a @property on a value type may only be a getter "
                    "(classes-inheritance.md §7)",
                    method.span);
            }
        }
    }
}

// Rule: a parameter whose type is not nullable may not default to None
// (functions-and-calls.md §2), and every parameter other than the receiver (a non-static method's
// first parameter -- positional, like CPython's self/cls convention, not a
// reserved name) must carry a type annotation (S5's own contract:
// "parameters are not inferred").
void check_params(const std::vector<Param>& params, bool has_receiver, const std::vector<natpy::frontend::TypeParamInfo>& own,
                   TypeResolver& resolver, DiagnosticSink& diagnostics) {
    // `def f[T = None](x: T = None)`: a call without `x` has no other T than None.
    const auto defaults_to_none = [&](const ResolvedType& type) {
        return type.is_type_param && std::any_of(own.begin(), own.end(), [&](const natpy::frontend::TypeParamInfo& p) {
                   return p.name == type.id.name && p.default_value != nullptr && is_none_literal(*p.default_value);
               });
    };
    for (size_t i = 0; i < params.size(); ++i) {
        const Param& param = params[i];
        if (i == 0 && has_receiver) continue;

        if (param.type == nullptr) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                      "parameter '" + param.name +
                                          "' has no type annotation; NatPy requires an explicit annotation on every "
                                          "parameter (the signature is the cross-module interface, so parameter "
                                          "types cannot be inferred)",
                                      param.span);
            continue;
        }

        if (param.default_expr == nullptr || !is_none_literal(*param.default_expr)) continue;

        DiagnosticSink scratch;  // don't double-report "unresolved type" here; resolve_interface's own
                                  // signature computation already reports that once.
        std::optional<ResolvedType> resolved = resolver.resolve(param.type, scratch);
        if (!resolved.has_value() || resolved->nullable || resolved->is_none_marker || defaults_to_none(*resolved)) continue;

        const std::string type = type_id_display(resolved->id, /*with_nullable=*/false);
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "parameter '" + param.name + "' has type '" + type +
                                      "', which does not hold None, and cannot default to None; write '" + type +
                                      " | None = None' instead",
                                  param.span);
    }
}

void check_all_functions(const ModuleOutline& outline, TypeResolver& resolver, DiagnosticSink& diagnostics) {
    auto activate = [&](const std::vector<natpy::frontend::TypeParamInfo>& own,
                        const std::vector<natpy::frontend::TypeParamInfo>& enclosing) {
        std::vector<std::string> names;
        for (const auto* params : {&own, &enclosing}) {
            for (const natpy::frontend::TypeParamInfo& p : *params) names.push_back(p.name);
        }
        resolver.set_active_type_params(std::move(names));
    };
    for (const FunctionSig& fn : outline.functions) {
        activate(fn.type_params, {});
        check_params(fn.params, /*has_receiver=*/false, fn.type_params, resolver, diagnostics);
    }
    for (const ClassDecl& cls : outline.classes) {
        for (const FunctionSig& method : cls.methods) {
            bool has_receiver = !method.is_static;
            activate(method.type_params, cls.type_params);
            check_params(method.params, has_receiver, method.type_params, resolver, diagnostics);
        }
    }
    resolver.clear_active_type_params();
}

// Counts the assignments to `receiver`'s `final_fields` below `node`, whatever path reaches them (modules.md §8); a nested
// function's are its own.
void collect_final_field_writes(const AstNode& node, const std::string& receiver, const std::set<std::string>& final_fields,
                                std::map<std::string, int>& counts) {
    if (node.kind() == "FunctionDef") return;
    const auto count = [&](const AstNode& target) {
        if (target.kind() != "Attribute" || target.node("value").string_field("id") != receiver) return;
        const std::string attr = *target.string_field("attr");
        if (final_fields.count(attr) != 0) ++counts[attr];
    };
    if (node.kind() == "Assign") {
        for (const AstNode& target : node.nodes("targets")) count(target);
    } else if (node.kind() == "AugAssign") {
        count(node.node("target"));
    }
    for_each_child(node, [&](const AstNode& c) { collect_final_field_writes(c, receiver, final_fields, counts); });
}

template <typename Visit>
void for_each_method(const ModuleOutline& outline, const ClassDecl& cls, Visit&& visit) {
    for (const AstNode& node : outline.ast.nodes("body")) {
        if (node.kind() != "ClassDef" || node.string_field("name") != cls.name) continue;
        for (const AstNode& member : node.nodes("body")) {
            if (member.kind() == "FunctionDef") visit(member);
        }
    }
}

// The name a method gives its receiver, or "" when it has none.
std::string receiver_of(const AstNode& method) {
    for (const AstNode& decorator : method.nodes("decorator_list")) {
        if (decorator.string_field("id") == "staticmethod") return "";
    }
    for (const char* params : {"posonlyargs", "args"}) {
        for (const AstNode& param : method.node("args").nodes(params)) return *param.string_field("arg");
    }
    return "";
}

// Rule: a class-body `Final` field is written at most once, and only in `__init__` (modules.md §8). The field emits no
// C++ `const`, so this check is all that enforces it.
void check_final_fields_not_violated(const ModuleOutline& outline, DiagnosticSink& diagnostics) {
    for (const ClassDecl& cls : outline.classes) {
        std::set<std::string> final_fields;
        for (const Field& f : cls.fields) {
            if (f.is_final) final_fields.insert(f.name);
        }
        for_each_method(outline, cls, [&](const AstNode& method) {
            std::map<std::string, int> writes;
            const std::string receiver = receiver_of(method);
            for (const AstNode& stmt : method.nodes("body")) collect_final_field_writes(stmt, receiver, final_fields, writes);
            for (const auto& [field_name, count] : writes) {
                if (method.string_field("name") != "__init__") {
                    diagnostics.emplace_back(Severity::Error, Stage::Check,
                                              "cannot assign to Final field '" + field_name + "' outside of '__init__'",
                                              method.span());
                } else if (count > 1) {
                    diagnostics.emplace_back(Severity::Error, Stage::Check,
                                              "Final field '" + field_name + "' is assigned more than once in '__init__'",
                                              method.span());
                }
            }
        });
    }
}

// `super().__init__(...)`
bool is_super_init_call(const AstNode& node) {
    if (node.kind() != "Call") return false;
    const AstNode& func = node.node("func");
    if (func.string_field("attr") != "__init__") return false;
    const AstNode& receiver = func.node("value");
    return receiver.kind() == "Call" && receiver.node("func").string_field("id") == "super";
}

// Rule: `enum.Enum`/`IntEnum`/`StrEnum` declaration restrictions
// (value-vs-reference.md §7's "won't implement" list, point 3, plus the
// implicit-final rule): `Flag`/`IntFlag` bases, the `int`/`str` + `Enum`
// mixed-base spelling (CPython's own `class X(int, Enum)` shape -- NatPy
// requires `IntEnum`/`StrEnum` instead) and subclassing an already-declared
// enum class (every enum is implicitly final, no `@final` opt-in needed).
// A bare `Enum`/`IntEnum`/`StrEnum` parameter annotation lowers the method to
// a C++ *member template* (value-vs-reference.md §7), and a member template
// cannot be virtual. On an ordinary reference class that would silently cost
// the method its virtual dispatch -- a subclass override would stop overriding
// anything -- so the annotation is confined to the shapes that never dispatch
// virtually in the first place: a @staticmethod/@classmethod, or a method of a
// class nothing can derive from (@final, @value_type, or an enum, which is
// implicitly final). @abstractmethod is rejected outright: a pure-virtual
// template has no spelling at all.
void check_enum_kind_method_params(const ModuleOutline& outline, TypeResolver& resolver,
                                    DiagnosticSink& diagnostics) {
    for (const ClassDecl& cls : outline.classes) {
        bool class_is_sealed = cls.is_final || cls.is_value_type;
        for (TypeExpr base : cls.bases) {
            std::optional<std::string> bn = simple_name_of(base);
            if (bn.has_value() && is_enum_base_name(*bn)) class_is_sealed = true;
        }
        for (const FunctionSig& m : cls.methods) {
            for (const Param& p : m.params) {
                if (p.type == nullptr) continue;
                // Resolved into a throwaway sink: this pass runs outside any
                // generic scope, so a `T` annotation here would otherwise
                // report a spurious "unresolved type name". Only the marker's
                // presence matters, and that never depends on scope.
                DiagnosticSink scratch;
                std::optional<ResolvedType> rt = resolver.resolve(p.type, scratch);
                // Only a plain `Enum` makes the method a member template;
                // IntEnum/StrEnum erase to int/str and stay ordinary
                // parameters (value-vs-reference.md §7).
                if (!rt.has_value() || !is_enum_base_marker(rt->id) || rt->id.name != "Enum") continue;
                if (m.is_abstract) {
                    diagnostics.emplace_back(
                        Severity::Error, Stage::Resolve,
                        "parameter '" + p.name + "' of abstract method '" + cls.name + "." + m.name +
                            "' cannot be annotated '" + rt->id.name +
                            "': the annotation lowers to a C++ member template, which cannot be pure virtual -- "
                            "annotate a concrete enum class instead (value-vs-reference.md §7)",
                        p.span);
                    continue;
                }
                if (m.is_static || m.is_classmethod || class_is_sealed) continue;
                diagnostics.emplace_back(
                    Severity::Error, Stage::Resolve,
                    "parameter '" + p.name + "' of method '" + cls.name + "." + m.name +
                        "' cannot be annotated '" + rt->id.name +
                        "': the annotation lowers to a C++ member template, which cannot be virtual, so an override "
                        "would silently stop overriding -- annotate a concrete enum class, or mark '" +
                        cls.name + "' @final (value-vs-reference.md §7)",
                    p.span);
            }
        }
    }
}

void check_enum_declaration(const ModuleOutline& outline, DiagnosticSink& diagnostics) {
    auto find_own_class_decl = [&](const std::string& name) -> const ClassDecl* {
        for (const ClassDecl& c : outline.classes) {
            if (c.name == name) return &c;
        }
        return nullptr;
    };
    for (const ClassDecl& cls : outline.classes) {
        bool has_enum_base = false;
        bool has_int_or_str_base = false;
        for (TypeExpr base : cls.bases) {
            std::optional<std::string> base_name = simple_name_of(base);
            if (!base_name.has_value()) continue;
            if (is_rejected_enum_base_name(*base_name)) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                          "class '" + cls.name + "' inherits from '" + *base_name +
                                              "', which NatPy does not support (value-vs-reference.md §7); "
                                              "enum.Flag/enum.IntFlag are not implemented -- declare an IntEnum "
                                              "with power-of-two literals (a composite member may be written "
                                              "'RW = R | W'), combine members with '|', '&' and '^' (the result is "
                                              "an int) and test a bit with '(value & Perm.X) != 0'",
                                          cls.span);
            }
            if (is_enum_base_name(*base_name)) has_enum_base = true;
            if (*base_name == "int" || *base_name == "str") has_int_or_str_base = true;

            const ClassDecl* base_decl = find_own_class_decl(*base_name);
            if (base_decl != nullptr) {
                bool base_is_enum = false;
                for (TypeExpr bb : base_decl->bases) {
                    std::optional<std::string> bn = simple_name_of(bb);
                    if (bn.has_value() && is_enum_base_name(*bn)) base_is_enum = true;
                }
                if (base_is_enum) {
                    diagnostics.emplace_back(
                        Severity::Error, Stage::Resolve,
                        "class '" + cls.name + "' cannot subclass enum class '" + *base_name +
                            "'; every enum class is implicitly final (value-vs-reference.md §7)",
                        cls.span);
                }
            }
        }
        if (has_enum_base && has_int_or_str_base) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                      "class '" + cls.name +
                                          "' mixes a built-in 'int'/'str' base with 'Enum'; use 'IntEnum' or "
                                          "'StrEnum' instead (value-vs-reference.md §7)",
                                      cls.span);
        }
    }
}

const ResolvedInterface* find_module(const std::string& module, const ResolvedInterface& own,
                                     const std::map<std::string, ResolvedInterface>& imports) {
    if (module == own.dotted_name) return &own;
    auto it = imports.find(module);
    return it == imports.end() ? nullptr : &it->second;
}

// A class of `own` or of one of its imports, by (module, name).
const ClassInterface* find_any_class(const TypeId& id, const ResolvedInterface& own,
                                     const std::map<std::string, ResolvedInterface>& imports) {
    const ResolvedInterface* iface = find_module(id.module, own, imports);
    if (iface == nullptr) return nullptr;
    auto cls = iface->classes.find(id.name);
    return cls == iface->classes.end() ? nullptr : &cls->second;
}

// The class or function a bare `Name` refers to in `own`'s scope: its SymbolEntry, or nullopt.
std::optional<SymbolEntry> resolve_symbol(const std::string& name, const ResolvedInterface& own) {
    auto it = own.symbol_table.find(name);
    if (it == own.symbol_table.end()) return std::nullopt;
    return it->second;
}

bool is_mutable_builtin_name(const std::string& name) {
    return name == "list" || name == "dict" || name == "set" || name == "bytearray";
}

// The display name of the mutable type `value` constructs (CPython rejects it as a field
// default), or nullopt.
std::optional<std::string> mutable_default_kind(const AstNode& value, const ResolvedInterface& own,
                                                const std::map<std::string, ResolvedInterface>& imports) {
    const std::string& kind = value.kind();
    if (kind == "List" || kind == "ListComp") return std::string("list");
    if (kind == "Dict" || kind == "DictComp") return std::string("dict");
    if (kind == "Set" || kind == "SetComp") return std::string("set");
    if (kind != "Call") return std::nullopt;
    const AstNode& func = natpy::frontend::callee_without_type_args(value);
    if (func.kind() != "Name") return std::nullopt;
    std::string name = func.string_field("id").value_or("");
    std::optional<SymbolEntry> sym = resolve_symbol(name, own);
    if (!sym.has_value()) return std::nullopt;
    if (sym->module == "builtins" && is_mutable_builtin_name(sym->name)) return sym->name;
    const ClassInterface* ci = find_any_class(TypeId{sym->module, sym->name, {}}, own, imports);
    if (ci != nullptr && dataclass_hash_action(*ci) == DataclassHashAction::Unhashable) return sym->name;
    return std::nullopt;
}

bool has_method(const ClassInterface& ci, const std::string& name) {
    return std::any_of(ci.methods.begin(), ci.methods.end(),
                       [&](const ResolvedFunction& m) { return m.name == name; });
}

void check_field_call(const ClassDecl& cls, const Field& field, DiagnosticSink& diagnostics) {
    const AstNode& call = *field.field_call;
    auto error = [&](const std::string& message) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve, message, field.span);
    };
    if (!cls.dataclass.present) {
        error("field() on '" + cls.name + "." + field.name + "' only applies to a @dataclass field");
        return;
    }
    if (!call.list("args").empty()) error("field() takes keyword arguments only");
    bool has_default = false;
    bool has_factory = false;
    for (const AstNode& kw_value : call.nodes("keywords")) {
        std::string name = kw_value.string_field("arg").value_or("");
        if (name == "default") {
            has_default = true;
        } else if (name == "default_factory") {
            has_factory = true;
        } else if (name != "compare" && name != "hash" && name != "repr" && name != "init") {
            error("field() option '" + (name.empty() ? std::string("**") : name) + "' on '" + cls.name + "." +
                  field.name + "' is not supported (supported: default, default_factory, init, compare, hash, repr)");
        }
    }
    if (has_default && has_factory) error("cannot specify both default and default_factory");
    if (field.default_factory == nullptr) return;
    const AstNode& factory = *field.default_factory;
    // A factory given by name arrives here as the lambda that calls it (canonical_markers.cpp).
    const AstNode* args = factory.kind() == "Lambda" ? &factory.node("args") : nullptr;
    const bool callable_shape = args != nullptr && args->list("args").empty() && args->list("posonlyargs").empty() &&
                                args->list("kwonlyargs").empty() && args->child("vararg") == nullptr &&
                                args->child("kwarg") == nullptr;
    if (!callable_shape) {
        error("default_factory of '" + cls.name + "." + field.name +
              "' must name a class or a function, or be a lambda with no parameters");
    }
}

// The parameters a call in a default value binds against: a class's constructor, a module
// function's, or a class's static method's/classmethod's. nullopt when the callee is none of
// those (or is generic -- a template's own defaults are rendered per instantiation).
std::optional<std::vector<ResolvedParam>> default_call_params(const AstNode& func, const ResolvedInterface& own,
                                                              const std::map<std::string, ResolvedInterface>& imports) {
    auto lookup = [&](const TypeId& id) { return find_any_class(id, own, imports); };
    const AstNode& name_node = func.kind() == "Attribute" ? func.node("value") : func;
    if (name_node.kind() != "Name") return std::nullopt;
    std::optional<SymbolEntry> sym = resolve_symbol(name_node.string_field("id").value_or(""), own);
    if (!sym.has_value()) return std::nullopt;
    const ClassInterface* cls = find_any_class(TypeId{sym->module, sym->name, {}}, own, imports);
    if (func.kind() == "Attribute") {
        if (cls == nullptr || !cls->type_params.empty()) return std::nullopt;
        std::string attr = func.string_field("attr").value_or("");
        for (const ResolvedFunction& m : cls->methods) {
            if (m.name == attr && (m.is_static || m.is_classmethod) && m.type_params.empty()) return m.params;
        }
        return std::nullopt;
    }
    if (cls != nullptr) {
        if (!cls->type_params.empty()) return std::nullopt;
        return constructor_params(*cls, lookup).value_or(std::vector<ResolvedParam>{});
    }
    // A symbol names its defining module, which is `own` or already resolved.
    const ResolvedInterface* iface = find_module(sym->module, own, imports);
    auto fn = iface->functions.find(sym->name);
    if (fn == iface->functions.end() || !fn->second.type_params.empty()) return std::nullopt;
    return fn->second.params;
}

// Rule: a default value is rendered from its own syntax into the declaration
// (functions-and-calls.md §2) -- a call inside one is bound to its callee's parameters there, so
// the callee has to be a plain class, function or static method/classmethod of this program,
// with every argument binding a positional-or-keyword parameter of it.
void check_default_expr(const AstNode& node, const std::string& owner, const natpy::diagnostics::SourceSpan& span,
                        const ResolvedInterface& own, const std::map<std::string, ResolvedInterface>& imports,
                        DiagnosticSink& diagnostics) {
    if (node.kind() == "Lambda") return;
    auto error = [&](const std::string& message) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve, "the default value of " + owner + " " + message,
                                  span);
    };
    if (node.kind() == "Call" && !node.list("keywords").empty()) {
        std::optional<std::vector<ResolvedParam>> params = default_call_params(node.node("func"), own, imports);
        if (!params.has_value()) {
            error("calls with keyword arguments something this compiler cannot bind them to; call a class, a "
                  "function or a static method of a non-generic class, or pass the arguments positionally");
            return;
        }
        for (const AstNode& kw_value : node.nodes("keywords")) {
            std::string name = kw_value.string_field("arg").value_or("");
            auto it = std::find_if(params->begin(), params->end(),
                                    [&](const ResolvedParam& p) { return p.name == name; });
            if (it == params->end()) {
                error("passes keyword argument '" + (name.empty() ? std::string("**") : name) +
                      "', which the callee has no parameter for");
            } else if (it->kind != natpy::frontend::ParamKind::PositionalOrKeyword &&
                       it->kind != natpy::frontend::ParamKind::PositionalOnly) {
                error("passes '" + name + "', a keyword-only or variadic parameter, which a default value cannot "
                      "bind; pass the arguments positionally");
            }
        }
    }
    for_each_child(node, [&](const AstNode& c) { check_default_expr(c, owner, span, own, imports, diagnostics); });
}

void check_default_values(const ModuleOutline& outline, const ResolvedInterface& own,
                          const std::map<std::string, ResolvedInterface>& imports, DiagnosticSink& diagnostics) {
    auto check_fn = [&](const FunctionSig& fn, const std::string& owner_prefix) {
        for (const Param& p : fn.params) {
            if (p.default_expr == nullptr) continue;
            check_default_expr(*p.default_expr, "parameter '" + p.name + "' of '" + owner_prefix + fn.name + "'",
                               p.span, own, imports, diagnostics);
        }
    };
    for (const FunctionSig& fn : outline.functions) check_fn(fn, "");
    for (const ClassDecl& cls : outline.classes) {
        for (const FunctionSig& m : cls.methods) check_fn(m, cls.name + ".");
        for (const Field& f : cls.fields) {
            if (f.default_expr != nullptr) {
                check_default_expr(*f.default_expr, "field '" + cls.name + "." + f.name + "'", f.span, own, imports,
                                   diagnostics);
            }
            if (f.default_factory != nullptr && f.default_factory->kind() == "Lambda") {
                const AstNode& body = f.default_factory->node("body");
                check_default_expr(body, "field '" + cls.name + "." + f.name + "'", f.span, own, imports,
                                   diagnostics);
            }
        }
    }
}

// The Python spelling of a final builtin class (collections.md §4a), or nullopt for any other base.
std::optional<std::string> final_builtin_name(const TypeId& base) {
    if (base.module != "builtins") return std::nullopt;
    if (base.name == "_OrderedDict") return "OrderedDict";
    if (base.name == "_VarTuple") return "tuple";
    return base.name;
}

// Collects every @final method name reachable from `ci`'s bases, mapped to its declaring class.
void collect_final_methods(const ClassInterface& ci, const ClassLookup& lookup, std::set<std::string>& visited,
                           std::map<std::string, std::string>& out) {
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = lookup(b.id);
        if (bci == nullptr || !visited.insert(bci->id.module + "." + bci->name).second) continue;
        for (const ResolvedFunction& m : bci->methods) {
            if (m.is_final) out.emplace(m.name, bci->name);
        }
        collect_final_methods(*bci, lookup, visited, out);
    }
}

// Method `m` of a reference class is a virtual slot, not a static or a member template.
bool is_virtual_slot(const ResolvedFunction& m) {
    return !m.is_static && !m.is_classmethod && m.type_params.empty() &&
           m.name != "__init__";
}

// Rule: an override of a `noexcept` slot is `noexcept` too (C++ [except.spec]). An override with a body is proven
// nothrow, or rejected, by S5.7 (noexcept-inference.md §4); one without a body must say so itself, and none may say
// `@__noexcept__(False)`. A reference dataclass cannot synthesize a dunder over such a slot.
void check_noexcept_overrides(const ClassDecl& cls, const ClassInterface& ci, const ClassLookup& lookup,
                              DiagnosticSink& diagnostics) {
    if (ci.is_value_type) return;
    for (const ResolvedFunction& m : ci.methods) {
        // A getter follows its root's slot whatever it says; S5.7 checks it (noexcept-inference.md §4).
        if (!is_virtual_slot(m) || emits_noexcept(m) || m.name.rfind("__natpy_get_", 0) == 0) continue;
        bool explicit_off = m.noexcept_spec == natpy::frontend::NoexceptSpec::Off;
        if (!explicit_off && !m.is_abstract) continue;
        std::set<std::string> owners = noexcept_slot_owners(ci, m.name, m.params.size(), lookup);
        if (owners.empty()) continue;
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "class '" + cls.name + "' overrides method '" + m.name +
                                     "', which is @__noexcept__ on base class " + quoted_class_list(owners) +
                                     (explicit_off ? "; an override of it cannot be @__noexcept__(False)"
                                                   : "; mark the abstract override @__noexcept__ too"),
                                 m.span);
    }
    if (!ci.dataclass.present || ci.is_interface) return;
    // Exactly the dunders emit_header.cpp's emit_ref_dataclass_dunders synthesizes.
    std::vector<std::string> synthesized;
    if (ci.dataclass.repr) synthesized.push_back("__repr__");
    if (ci.dataclass.eq) synthesized.push_back("__eq__");
    if (dataclass_hash_action(ci) != DataclassHashAction::Inherit) synthesized.push_back("__hash__");
    if (ci.dataclass.order) {
        for (const char* d : {"__lt__", "__le__", "__gt__", "__ge__"}) synthesized.push_back(d);
    }
    for (const std::string& dunder : synthesized) {
        bool declared = std::any_of(ci.methods.begin(), ci.methods.end(),
                                    [&](const ResolvedFunction& m) { return m.name == dunder; });
        if (declared) continue;
        std::set<std::string> owners = noexcept_slot_owners(ci, dunder, std::nullopt, lookup);
        if (owners.empty()) continue;
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "dataclass '" + cls.name + "' would synthesize '" + dunder +
                                     "' over a @__noexcept__ method of base class " + quoted_class_list(owners) +
                                     "; define it explicitly with @__noexcept__",
                                 cls.span);
    }
}

// The nearest base method named `name` on any base path of `ci`, and the base declaring it.
std::optional<std::pair<const ClassInterface*, const ResolvedFunction*>> nearest_base_method(
    const ClassInterface& ci, const std::string& name, const ClassLookup& lookup, std::set<std::string>& visited) {
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = lookup(b.id);
        if (bci == nullptr || !visited.insert(bci->id.module + "." + bci->name).second) continue;
        for (const ResolvedFunction& m : bci->methods) {
            if (m.name == name) return std::make_pair(bci, &m);
        }
        if (auto found = nearest_base_method(*bci, name, lookup, visited)) return found;
    }
    return std::nullopt;
}

// Rules A and B of modules.md §5: a value type inherits only from value types, and overrides none of its base's methods;
// and only a value type inherits from one, whose struct has no object to share its identity.
void check_value_type_bases(const ClassDecl& cls, const ClassInterface& ci, const ClassLookup& lookup,
                            DiagnosticSink& diagnostics) {
    if (!cls.is_value_type) {
        for (const ResolvedBase& b : ci.bases) {
            const ClassInterface* base = lookup(b.id);
            if (ci.is_value_type || base == nullptr || !base->is_value_type || base->enum_kind != EnumKind::None) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "class '" + cls.name + "' cannot inherit from value type '" +
                                         type_id_display(b.id, /*with_nullable=*/false) + "' -- make it a @value_type too",
                                     cls.span);
        }
        return;  // an enum is a value type too, over a base of its own kind
    }
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* base = lookup(b.id);
        if (base == nullptr) continue;  // `object`, an enum's or an exception's marker
        // An instantiated interface has no fields the struct would have to hold.
        if (b.category == TypeCategory::Reference || (b.category == TypeCategory::Interface && b.id.args.empty())) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "value type '" + cls.name + "' cannot inherit from non-value-type base '" +
                                         type_id_display(b.id, /*with_nullable=*/false) +
                                         "'; a @value_type class may only inherit from another @value_type class",
                                     cls.span);
        }
        if (!base->is_value_type || !b.id.args.empty()) continue;
        for (const FunctionSig& method : cls.methods) {
            if (!has_method(*base, method.name)) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "value type '" + cls.name + "' overrides method '" + method.name +
                                         "' defined by its value-type base '" + base->name +
                                         "'; method overrides are not permitted on value types",
                                     method.span);
        }
    }
}

// Rule: a base is a class: not a number, a function or tuple type, a class value, `None` or a `T | None`.
void check_bases_are_classes(const ClassDecl& cls, const ClassInterface& ci, DiagnosticSink& diagnostics) {
    if (ci.enum_kind != EnumKind::None) return;  // `class C(int, Enum)` has its own diagnostic
    static const std::set<std::string> kNoClass = {"int", "float", "bool", "Callable", "tuple", "type", "None"};
    for (const ResolvedBase& b : ci.bases) {
        const bool builtin = b.id.module.empty() || b.id.module == "builtins";
        if (!b.id.nullable && !is_native_cpp_module(b.id.module) && !(builtin && kNoClass.count(b.id.name) != 0)) continue;
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "class '" + cls.name + "' cannot inherit from '" +
                                     type_id_display(b.id, /*with_nullable=*/true) + "', which is not a class",
                                 cls.span);
    }
}

// Rule: a `super().__init__(...)` that reaches `object.__init__` passes it nothing, as CPython's TypeError says.
void check_super_init_args(const AstNode& node, const ClassDecl& cls, DiagnosticSink& diagnostics) {
    if (is_super_init_call(node) && !(node.list("args").empty() && node.list("keywords").empty())) {
        diagnostics.emplace_back(Severity::Error, Stage::Check,
                                  "'object.__init__()' takes no arguments -- class '" + cls.name +
                                      "' has no base class to forward them to",
                                  node.span());
    }
    for_each_child(node, [&](const AstNode& c) { check_super_init_args(c, cls, diagnostics); });
}

// Rule: a static or class method cannot take the name of a base's instance method, nor an instance method the
// name of a base's static or class method. Instance methods dispatch through C++ virtual functions and static ones
// do not, so the base's caller would never reach the replacement CPython calls.
void check_static_instance_mixing(const ClassDecl& cls, const ClassInterface& ci, const ClassLookup& lookup,
                                  DiagnosticSink& diagnostics) {
    if (ci.is_value_type) return;
    auto kind = [](const ResolvedFunction& m) {
        return m.is_static ? std::string("static method") : m.is_classmethod ? "class method" : "instance method";
    };
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == "__init__" || m.name.rfind("__natpy_", 0) == 0 || is_private_method(m)) continue;
        std::set<std::string> visited;
        auto base = nearest_base_method(ci, m.name, lookup, visited);
        if (!base.has_value()) continue;
        const ResolvedFunction& bm = *base->second;
        bool own_static = m.is_static || m.is_classmethod;
        bool base_static = bm.is_static || bm.is_classmethod;
        if (own_static == base_static || base->first->is_value_type) continue;
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "the " + kind(m) + " '" + m.name + "' of class '" + cls.name + "' replaces the " +
                                     kind(bm) + " '" + bm.name + "' of base class '" + base->first->name +
                                     "'; a call through the base would not reach it (rename one of them)",
                                 m.span);
    }
}

}  // namespace

bool super_init_is_object_init(const ClassInterface& ci, const ClassLookup& lookup) {
    return std::all_of(ci.bases.begin(), ci.bases.end(), [&](const ResolvedBase& b) {
        if (b.id.module.empty() && b.id.name == "object") return true;
        const ClassInterface* base = lookup(b.id);
        return base != nullptr && !base->dataclass.present && !has_method(*base, "__init__") &&
               super_init_is_object_init(*base, lookup);
    });
}

// Rule: a @final class has no subclass, and a @final method is overridden by no class below it --
// checked on resolved bases, so a subscripted (`Box[int]`), module-qualified (`m.Base`), aliased
// or implicitly-imported builtin base is covered exactly like a bare name.
// `__next__` advances and `__value__` reads (dunder-methods.md §8): CPython's value-returning `__next__` alone is not
// something a loop can drive.
static void check_iterator_protocol(const ClassDecl& cls, const ClassInterface& ci, const ClassLookup& lookup,
                                    DiagnosticSink& diagnostics) {
    const ResolvedFunction* next = nullptr;
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == "__next__") next = &m;
    }
    if (next == nullptr) return;
    for (const TypeId& id : class_mro(ci.id, lookup)) {
        const ClassInterface* c = lookup(id);
        if (c == nullptr) continue;
        for (const ResolvedFunction& m : c->methods) {
            if (m.name == "__value__") return;
        }
    }
    diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                             "class '" + cls.name +
                                 "' defines '__next__' without '__value__': a NatPy iterator's '__next__(self) -> bool' "
                                 "advances and '__value__(self) -> T' reads the element; or write '__iter__' as a "
                                 "generator",
                             next->span);
}

void check_final_inheritance(const ModuleOutline& outline, const ResolvedInterface& own,
                             const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                             DiagnosticSink& diagnostics) {
    ClassLookup lookup = [&](const TypeId& id) { return find_any_class(id, own, already_resolved_imports); };
    for (const ClassDecl& cls : outline.classes) {
        const ClassInterface& ci = own.classes.at(cls.name);
        for (const ResolvedBase& b : ci.bases) {
            const ClassInterface* bci = lookup(b.id);
            if (bci == nullptr || !bci->is_final) continue;
            std::optional<std::string> builtin = final_builtin_name(b.id);
            std::string message = "class '" + cls.name + "' cannot inherit from '" + builtin.value_or(bci->name) +
                                  "', which is marked @final";
            if (builtin.has_value()) {
                message += " (NatPy builtins are final so their methods devirtualize); hold a '" + *builtin +
                           "' field instead";
            }
            diagnostics.emplace_back(Severity::Error, Stage::Resolve, message, cls.span);
        }
        std::set<std::string> visited;
        std::map<std::string, std::string> final_methods;
        collect_final_methods(ci, lookup, visited, final_methods);
        for (const FunctionSig& method : cls.methods) {
            auto it = final_methods.find(method.name);
            if (it == final_methods.end()) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "class '" + cls.name + "' overrides method '" + method.name +
                                         "', which is marked @final on base class '" + it->second +
                                         "' (as is any method returning its class at a larger instantiation, "
                                         "generics.md §2a)",
                                     method.span);
        }
        check_bases_are_classes(cls, ci, diagnostics);
        check_value_type_bases(cls, ci, lookup, diagnostics);
        if (super_init_is_object_init(ci, lookup)) {
            for_each_method(outline, cls, [&](const AstNode& method) {
                if (method.string_field("name") == "__init__") check_super_init_args(method, cls, diagnostics);
            });
        }
        check_noexcept_overrides(cls, ci, lookup, diagnostics);
        check_static_instance_mixing(cls, ci, lookup, diagnostics);
        check_iterator_protocol(cls, ci, lookup, diagnostics);
    }
}


namespace {

// The reason a `@__inline__` definition cannot be spelled in the header, or empty when it can.
std::string inline_rejection(const FunctionSig& fn, const ClassInterface* ci) {
    if (!fn.decorator_apps.empty()) return "a user decorator wraps it into a function emitted in the .cpp";
    if (fn.is_lru_cached) return "an @lru_cache function keeps its cache in the .cpp";
    if (fn.is_generator) return "a generator is a coroutine whose frame the .cpp owns";
    if (fn.is_abstract) return "an abstract method has no body";
    if (ci != nullptr) {
        if (ci->enum_kind != natpy::sema::EnumKind::None) return "an enum member is emitted by the enum's own struct";
        if (ci->is_value_type && (fn.name == "__init__" || fn.name == "__del__")) {
            return "a value type's __init__ and __del__ are its constructor and destructor";
        }
    }
    return "";
}

}  // namespace

std::vector<std::string> missing_type_arguments(const TypeId& id, const ClassLookup& lookup) {
    std::vector<std::string> out;
    if (id.name == "type") return out;
    const ClassInterface* ci = lookup(id);
    if (ci != nullptr && !ci->type_params.empty() && id.args.empty()) {
        std::string params;
        for (const ResolvedTypeParam& tp : ci->type_params) params += (params.empty() ? "" : ", ") + tp.name;
        out.push_back("generic class '" + ci->name + "' needs its type arguments here: '" + ci->name + "[" + params + "]'");
    }
    for (const TypeId& arg : id.args) {
        for (std::string& message : missing_type_arguments(arg, lookup)) out.push_back(std::move(message));
    }
    return out;
}

// Rule: a generic class in a signature, a field, a base or a type parameter's default has its type arguments: C++ has no
// type for a bare `list`. `type[list]` is the class itself.
void check_type_arguments(const ResolvedInterface& own, const std::map<std::string, ResolvedInterface>& imports,
                          DiagnosticSink& diagnostics) {
    const auto check = [&](const TypeId& id, const SourceSpan& span) {
        for (std::string& message : missing_type_arguments(id, [&](const TypeId& c) { return find_any_class(c, own, imports); })) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve, std::move(message), span);
        }
    };
    // Inside `class Box[T]`, C++ reads a parameter `other: Box` or `other: Box | None` as the class at hand.
    const auto check_function = [&](const ResolvedFunction& fn, const ClassInterface* owner) {
        for (const ResolvedParam& p : fn.params) {
            TypeId id = p.type.id;
            id.nullable = false;
            if (owner == nullptr || id != owner->id) check(id, p.span);
        }
        check(fn.return_type.id, fn.span);
    };
    for (const auto& [name, fn] : own.functions) check_function(fn, nullptr);
    for (const auto& [name, ci] : own.classes) {
        for (const ResolvedTypeParam& tp : ci.type_params) {
            if (tp.default_value.has_value()) check(tp.default_value->id, ci.span);
        }
        for (const ResolvedBase& b : ci.bases) check(b.id, ci.span);
        for (const ResolvedField& f : ci.fields) check(f.type.id, f.span);
        for (const ResolvedFunction& m : ci.methods) check_function(m, &ci);
    }
}

void check_inline_members(const ModuleOutline& outline, const ResolvedInterface& own, DiagnosticSink& diagnostics) {
    const auto check = [&](const FunctionSig& fn, const ClassInterface* ci) {
        if (!fn.is_inline || !fn.type_params.empty()) return;  // a generic is header-only already
        const std::string why = inline_rejection(fn, ci);
        if (why.empty()) return;
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 (ci != nullptr ? "method '" + ci->name + "." : "'") + fn.name + "' cannot be @__inline__: " + why +
                                     " (@__inline__ defines the " + (ci != nullptr ? "method" : "function") +
                                     " in the module's header)",
                                 fn.span);
    };
    for (const FunctionSig& fn : outline.functions) check(fn, nullptr);
    for (const ClassDecl& cls : outline.classes) {
        const ClassInterface& ci = own.classes.at(cls.name);
        if (!ci.type_params.empty()) continue;
        for (const FunctionSig& fn : cls.methods) check(fn, &ci);
    }
}

// A field named like a property a base class declares: CPython's property is a data descriptor, so it keeps
// answering reads, and assigning the field (in `__init__`, or a dataclass's own) runs the setter -- or raises
// AttributeError without one. NatPy would give the class a second, unrelated member instead.
void check_field_shadows_base_property(const ClassDecl& cls, const ClassInterface& ci, const ResolvedInterface& own,
                                       const std::map<std::string, ResolvedInterface>& imports,
                                       DiagnosticSink& diagnostics) {
    for (const Field& field : cls.fields) {
        std::vector<TypeId> pending;
        for (const ResolvedBase& b : ci.bases) pending.push_back(b.id);
        std::set<std::string> seen;
        while (!pending.empty()) {
            TypeId id = pending.back();
            pending.pop_back();
            if (!seen.insert(id.module + "." + id.name).second) continue;
            const ClassInterface* base = find_any_class(id, own, imports);
            if (base == nullptr) continue;
            const bool has_property = std::any_of(base->properties.begin(), base->properties.end(),
                                                  [&](const PropertyInfo& p) { return p.name == field.name; });
            if (has_property) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "field '" + field.name + "' of class '" + cls.name + "' shadows the property '" +
                                             field.name + "' of its base class '" + base->name +
                                             "' -- rename the field, or override the property instead",
                                         field.span);
                break;
            }
            for (const ResolvedBase& b : base->bases) pending.push_back(b.id);
        }
    }
}

// Rule: `name = value` in the body of a class that is no Enum declares nothing here -- a field and a class variable are
// annotated, and an alias of a method above it is a method by now (desugar_method_alias.h). A dunder bound to a plain
// value (`__slots__ = (...)`, `__hash__ = None`) is left alone.
void check_class_body_assignments(const ClassDecl& cls, const ClassInterface& ci, DiagnosticSink& diagnostics) {
    if (ci.enum_kind != natpy::sema::EnumKind::None) return;
    for (const ClassDecl::EnumMember& m : cls.enum_members) {
        const std::string kind = m.value->kind();
        const bool names_function = kind == "Name" || kind == "Attribute" || kind == "Lambda";
        if (m.name.rfind("__", 0) == 0 && !names_function) continue;
        // Another starting value for a field of a base (classes-inheritance.md §4c).
        if (std::any_of(ci.fields.begin(), ci.fields.end(), [&](const ResolvedField& f) { return f.name == m.name; })) continue;
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "'" + m.name + "' in the body of class '" + cls.name +
                                     "' is not supported: only a method defined above it in the class can be given "
                                     "another name; annotate a value ('" + m.name + ": ClassVar[T] = ...')",
                                 m.span);
    }
}

void validate_dataclasses(const ModuleOutline& outline, const ResolvedInterface& own,
                          const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                          DiagnosticSink& diagnostics) {
    check_default_values(outline, own, already_resolved_imports, diagnostics);
    for (const ClassDecl& cls : outline.classes) {
        for (const Field& field : cls.fields) {
            if (field.field_call != nullptr) check_field_call(cls, field, diagnostics);
        }
        const ClassInterface& ci = own.classes.at(cls.name);
        check_field_shadows_base_property(cls, ci, own, already_resolved_imports, diagnostics);
        check_class_body_assignments(cls, ci, diagnostics);
        // The dunders CPython calls implicitly from its object- and class-creation, attribute-lookup and pickle machinery
        // (dunder-methods.md §11-12): NatPy has none of that machinery, so a definition would never be called
        // where CPython calls it -- rejected rather than silently ignored.
        static const std::set<std::string> kNeverCalledDunders = {
            "__new__", "__init_subclass__", "__set_name__", "__getattr__", "__getattribute__", "__setattr__",
            "__delattr__", "__dir__", "__class_getitem__", "__mro_entries__", "__reduce__", "__reduce_ex__",
            "__getnewargs__", "__getnewargs_ex__", "__getstate__", "__setstate__"};
        for (const FunctionSig& m : cls.methods) {
            if (kNeverCalledDunders.count(m.name) == 0) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "'" + cls.name + "." + m.name + "' would never be called: CPython calls '" +
                                         m.name + "' from its dynamic object- and class-creation, attribute-lookup or pickle "
                                         "machinery, which NatPy's statically resolved classes do not have "
                                         "(dunder-methods.md §11-12)",
                                     m.span);
        }
        if (!cls.dataclass.present) continue;
        auto error = [&](const std::string& message) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve, message, cls.span);
        };
        if (ci.dataclass.unsafe_hash && has_method(ci, "__hash__")) {
            error("cannot overwrite attribute __hash__ in class '" + ci.name +
                  "': @dataclass(unsafe_hash=True) synthesizes it");
        }
        if (ci.dataclass.order && !ci.dataclass.eq) error("eq must be true if order is true");
        if (ci.dataclass.order) {
            for (const char* dunder : {"__lt__", "__le__", "__gt__", "__ge__"}) {
                if (has_method(ci, dunder)) {
                    error(std::string("cannot overwrite attribute ") + dunder + " in class '" + ci.name +
                          "': @dataclass(order=True) synthesizes it; consider functools.total_ordering");
                }
            }
        }
        for (const Field& field : cls.fields) {
            // A ClassVar is shared class state, not a field: CPython's dataclasses skip it entirely.
            if (field.default_expr == nullptr || classvar_annotation_inner(field.type).has_value()) continue;
            if (std::optional<std::string> kind = mutable_default_kind(*field.default_expr, own, already_resolved_imports)) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                          "mutable default '" + *kind + "' for field '" + field.name +
                                              "' is not allowed: use default_factory",
                                          field.span);
            }
        }
        for (const ResolvedFunction& m : ci.methods) {
            if (m.name != "__post_init__") continue;
            if (!m.params.empty()) {
                error("'__post_init__' of dataclass '" + ci.name +
                      "' takes no parameters besides 'self': InitVar fields are not supported (dataclasses.md §6a)");
            }
            if (m.is_static || m.is_classmethod || m.is_generator) {
                error("'__post_init__' of dataclass '" + ci.name + "' must be an ordinary method");
            }
        }
        if (!ci.dataclass.init || has_method(ci, "__init__")) continue;
        auto lookup = [&](const TypeId& id) { return find_any_class(id, own, already_resolved_imports); };
        const ResolvedField* last_default = nullptr;
        for (const ResolvedField& f : dataclass_fields(ci, lookup)) {
            if (!f.init) continue;
            if (f.has_default) {
                last_default = &f;
            } else if (last_default != nullptr) {
                error("non-default argument '" + f.name + "' follows default argument '" + last_default->name +
                      "' in dataclass '" + ci.name + "'");
                break;
            }
        }
    }
}

// Rule: a class or a PEP 695 type parameter cannot be named like a C++ keyword or a reserved C++ name (`new`,
// `auto`, `friend`, `NULL`, ...). Variables, functions and parameters are renamed in the emitted C++
// (cpp_safe_identifier); a class name and a type parameter are spelled in every type the program writes, so they
// keep the source spelling and are rejected instead.
void check_cpp_reserved_names(const ModuleOutline& outline, DiagnosticSink& diagnostics) {
    auto check_type_params = [&](const std::vector<TypeParamInfo>& params, const SourceSpan& span) {
        for (const TypeParamInfo& tp : params) {
            if (!natpy::codegen::is_reserved_in_cpp(tp.name)) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "type parameter '" + tp.name +
                                         "' is a reserved word in C++, which NatPy compiles to; rename it",
                                     span);
        }
    };
    for (const ClassDecl& cls : outline.classes) {
        if (natpy::codegen::is_reserved_in_cpp(cls.name)) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "class '" + cls.name +
                                         "' is named like a reserved word in C++, which NatPy compiles to; rename it",
                                     cls.span);
        }
        check_type_params(cls.type_params, cls.span);
        for (const FunctionSig& m : cls.methods) check_type_params(m.type_params, m.span);
    }
    for (const FunctionSig& fn : outline.functions) check_type_params(fn.type_params, fn.span);
}

void validate_module(const ModuleOutline& outline, TypeResolver& resolver, DiagnosticSink& diagnostics) {
    check_value_type_init_false(outline, diagnostics);
    check_value_type_property_getter_only(outline, diagnostics);
    check_enum_declaration(outline, diagnostics);
    check_enum_kind_method_params(outline, resolver, diagnostics);
    check_final_fields_not_violated(outline, diagnostics);
    check_all_functions(outline, resolver, diagnostics);
    check_cpp_reserved_names(outline, diagnostics);
}

}  // namespace natpy::sema
