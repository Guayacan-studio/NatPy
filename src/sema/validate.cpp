#include "validate.h"

#include <algorithm>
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

// Resolves `name` to an imported class's full cross-module ClassInterface
// (is_final, methods, bases, ...), or nullptr when `name` isn't an imported
// class or its module hasn't been resolved yet. Reuses TypeResolver's own
// from_import_aliases lookup (types.cpp's classify_class_by_name /
// is_value_type_class do the identical two-step lookup) rather than
// reinventing import resolution here; `already_resolved_imports` is the
// same map interface.cpp's resolve_interface already threads through S3's
// import-wave order, so every module `outline.imports` references is
// present by the time this module is validated.
const ClassInterface* find_imported_class_iface(
    const TypeResolver& resolver, const std::string& name,
    const std::map<std::string, ResolvedInterface>& already_resolved_imports) {
    const auto& aliases = resolver.context().from_import_aliases;
    auto alias_it = aliases.find(name);
    if (alias_it == aliases.end()) return nullptr;
    const auto& [module, symbol] = alias_it->second;
    auto mod_it = already_resolved_imports.find(module);
    if (mod_it == already_resolved_imports.end()) return nullptr;
    auto cls_it = mod_it->second.classes.find(symbol);
    return cls_it == mod_it->second.classes.end() ? nullptr : &cls_it->second;
}

std::optional<std::string> simple_name_of(TypeExpr expr) {
    if (expr == nullptr) return std::nullopt;
    if (expr->kind() == "Name") return expr->string_field("id");
    if (expr->kind() == "Attribute") return expr->string_field("attr");
    return std::nullopt;
}

// Rule: value-type inheritance only from value types (modules.md §5 Rule A).
void check_value_type_inheritance(const ModuleOutline& outline, TypeResolver& resolver, DiagnosticSink& diagnostics) {
    for (const ClassDecl& cls : outline.classes) {
        if (!cls.is_value_type) continue;
        for (TypeExpr base : cls.bases) {
            std::optional<std::string> base_name = simple_name_of(base);
            if (!base_name.has_value()) continue;
            std::optional<TypeCategory> base_category = resolver.classify_class_by_name(*base_name);
            if (!base_category.has_value()) continue;  // unresolved/marker base; best-effort skip
            if (*base_category != TypeCategory::Value) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                          "value type '" + cls.name + "' cannot inherit from non-value-type base '" +
                                              *base_name +
                                              "'; a @value_type class may only inherit from another @value_type "
                                              "class",
                                          cls.span);
            }
        }
    }
}

// Rule: no method override on value types (modules.md §5 Rule B).
void check_value_type_no_override(const ModuleOutline& outline, TypeResolver& resolver,
                                  const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                                  DiagnosticSink& diagnostics) {
    for (const ClassDecl& cls : outline.classes) {
        if (!cls.is_value_type) continue;
        for (TypeExpr base : cls.bases) {
            std::optional<std::string> base_name = simple_name_of(base);
            if (!base_name.has_value()) continue;
            if (!resolver.is_value_type_class(*base_name)) continue;
            // Method names are directly available for an own-module base
            // through this narrow lookup (see TypeResolver::
            // own_class_method_names); a base imported from another module
            // falls back to its already-resolved ClassInterface.
            std::vector<std::string> base_methods;
            if (std::optional<std::vector<std::string>> own = resolver.own_class_method_names(*base_name)) {
                base_methods = *std::move(own);
            } else if (const ClassInterface* iface =
                           find_imported_class_iface(resolver, *base_name, already_resolved_imports)) {
                base_methods.reserve(iface->methods.size());
                for (const ResolvedFunction& m : iface->methods) base_methods.push_back(m.name);
            } else {
                continue;
            }
            for (const FunctionSig& method : cls.methods) {
                if (std::find(base_methods.begin(), base_methods.end(), method.name) != base_methods.end()) {
                    diagnostics.emplace_back(
                        Severity::Error, Stage::Resolve,
                        "value type '" + cls.name + "' overrides method '" + method.name +
                            "' defined by its value-type base '" + *base_name +
                            "'; method overrides are not permitted on value types",
                        method.span);
                }
            }
        }
    }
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

// Rule: Ref<T> parameters may not default to None (functions-and-calls.md
// §2), and every parameter other than the receiver (a non-static method's
// first parameter -- positional, like CPython's self/cls convention, not a
// reserved name) must carry a type annotation (S5's own contract:
// "parameters are not inferred").
void check_params(const std::vector<Param>& params, bool has_receiver, TypeResolver& resolver,
                   DiagnosticSink& diagnostics) {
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

        if (!param.has_default || param.default_expr == nullptr || !is_none_literal(*param.default_expr)) {
            continue;
        }

        DiagnosticSink scratch;  // don't double-report "unresolved type" here; resolve_interface's own
                                  // signature computation already reports that once.
        std::optional<ResolvedType> resolved = resolver.resolve(param.type, scratch);
        if (!resolved.has_value() || resolved->nullable || resolved->category == TypeCategory::Value) {
            continue;
        }

        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "parameter '" + param.name + "' has type '" + resolved->id.name +
                                      "' (a non-nullable reference type) and cannot default to None; write '" +
                                      resolved->id.name + " | None = None' instead",
                                  param.span);
    }
}

// Rule: at most one `*args`, at most one `**kwargs`, and both -- when
// present -- must be trailing in the parameter list (functions-and-calls.md
// §8). Python's own grammar already enforces most of this shape at parse
// time (there's no syntax for two `*args` or a `**kwargs` before a later
// positional parameter), so this is a defensive, NatPy-level restatement of
// the same rule rather than a check expected to ever legitimately fire on
// parser-accepted input -- consistent with how check_value_type_inheritance/
// check_value_type_no_override above restate rules the parser doesn't cover.
void check_variadic_shape(const std::vector<Param>& params, const std::string& fn_name,
                           DiagnosticSink& diagnostics) {
    using natpy::frontend::ParamKind;
    size_t vararg_count = 0;
    size_t kwarg_count = 0;
    std::optional<size_t> vararg_index;
    std::optional<size_t> kwarg_index;
    for (size_t i = 0; i < params.size(); ++i) {
        if (params[i].kind == ParamKind::VarArg) {
            ++vararg_count;
            if (!vararg_index.has_value()) vararg_index = i;
        } else if (params[i].kind == ParamKind::KwArg) {
            ++kwarg_count;
            if (!kwarg_index.has_value()) kwarg_index = i;
        }
    }
    if (vararg_count > 1) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "function '" + fn_name + "' declares more than one '*args' parameter",
                                  params[*vararg_index].span);
    }
    if (kwarg_count > 1) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "function '" + fn_name + "' declares more than one '**kwargs' parameter",
                                  params[*kwarg_index].span);
    }
    // Trailing shape: nothing positional-only/positional-or-keyword may
    // follow a '*args' or '**kwargs' parameter, and '**kwargs' (when
    // present) must be the very last parameter.
    if (kwarg_index.has_value() && *kwarg_index != params.size() - 1) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "function '" + fn_name + "': '**kwargs' parameter must be the last parameter",
                                  params[*kwarg_index].span);
    }
    if (vararg_index.has_value()) {
        for (size_t i = *vararg_index + 1; i < params.size(); ++i) {
            ParamKind k = params[i].kind;
            if (k == ParamKind::PositionalOnly || k == ParamKind::PositionalOrKeyword) {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Resolve,
                    "function '" + fn_name + "': parameter '" + params[i].name +
                        "' follows '*args' but is not keyword-only; only keyword-only parameters or '**kwargs' "
                        "may follow '*args'",
                    params[i].span);
            }
        }
    }
}

// Rule: among PositionalOnly/PositionalOrKeyword parameters, once one
// carries a default, every later one of that same kind must too --
// Python's own "non-default argument follows default argument" SyntaxError,
// restated at this layer the same way check_variadic_shape restates the
// parser's `*args`/`**kwargs` grammar shape (this file's own top-of-file
// convention), rather than left to the generated C++ to reject (a
// non-default C++ parameter can't follow a default one).
//
// A KeywordOnly parameter (the `*` marker) is exempt: it may be required or defaulted in any order,
// since it is either bundled into the keyword-only struct or, unbundled, an ordinary trailing C++
// parameter whose earlier siblings then carry no C++ default (codegen's first_cpp_default_param_index).
void check_positional_default_ordering(const std::vector<Param>& params, const std::string& fn_name,
                                        bool has_receiver, DiagnosticSink& diagnostics) {
    using natpy::frontend::ParamKind;
    bool seen_default = false;
    for (size_t i = 0; i < params.size(); ++i) {
        const Param& p = params[i];
        if (i == 0 && has_receiver) continue;
        if (p.kind == ParamKind::VarArg || p.kind == ParamKind::KwArg) continue;
        // Keyword-only parameters may mix defaults in any order, bundled or not: an unbundled required one
        // drops the C++ defaults ahead of it (codegen's first_cpp_default_param_index), since every call
        // binds those parameters explicitly.
        if (p.kind == ParamKind::KeywordOnly) continue;
        if (p.has_default) {
            seen_default = true;
        } else if (seen_default) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                      "parameter '" + p.name + "' of '" + fn_name +
                                          "' has no default but follows a defaulted parameter; non-default "
                                          "arguments must not follow default arguments (mark it keyword-only "
                                          "with a leading '*' if it needs to follow one)",
                                      p.span);
        }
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
        check_params(fn.params, /*has_receiver=*/false, resolver, diagnostics);
        check_variadic_shape(fn.params, fn.name, diagnostics);
        check_positional_default_ordering(fn.params, fn.name, /*has_receiver=*/false, diagnostics);
    }
    for (const ClassDecl& cls : outline.classes) {
        for (const FunctionSig& method : cls.methods) {
            bool has_receiver = !method.is_static;
            activate(method.type_params, cls.type_params);
            check_params(method.params, has_receiver, resolver, diagnostics);
            check_variadic_shape(method.params, cls.name + "." + method.name, diagnostics);
            check_positional_default_ordering(method.params, cls.name + "." + method.name, has_receiver,
                                               diagnostics);
        }
    }
    resolver.clear_active_type_params();
}

// Rule: a class-body `Final` field (final-constants.md, Field::is_final --
// `x: Final[T]`) may be written at most once, and only from within
// `__init__` -- enforced purely at this semantic layer, since the field
// itself emits no C++ `const` (Field::is_final's own comment explains why).
// FunctionSig carries no body reference (S2's own "never enter a function
// body" charter, generator-detection aside), so this walks the class's raw
// ClassDef AST directly (found by name in ModuleOutline::ast) rather than
// FunctionSig/ClassDecl.
bool is_self_final_field_target(const AstNode& target, const std::string& receiver_name,
                                 const std::set<std::string>& final_fields, std::string& field_out) {
    if (receiver_name.empty()) return false;
    if (target.kind() != "Attribute") return false;
    const AstNode* value = target.child("value");
    if (value == nullptr || value->kind() != "Name" || value->string_field("id").value_or("") != receiver_name) {
        return false;
    }
    std::string attr = target.string_field("attr").value_or("");
    if (final_fields.count(attr) == 0) return false;
    field_out = attr;
    return true;
}

// Generic recursive walk (mirrors outline.cpp's subtree_contains_yield):
// counts every `self.<final field> = ...` / augmented-assignment write
// found anywhere in `node`'s subtree, stopping at (not descending into) a
// nested `FunctionDef`/`AsyncFunctionDef`/`Lambda` -- a nested closure's own
// write is that closure's concern, not this method's. Conservatively counts
// every *syntactic* occurrence rather than attempting control-flow-sensitive
// "exactly one path assigns" analysis (e.g. an if/else where only one arm
// assigns is still flagged as two writes) -- see Field::is_final's own
// comment on this being a deliberately conservative first cut.
void collect_self_final_field_writes(const AstNode& node, const std::string& receiver_name,
                                      const std::set<std::string>& final_fields,
                                      std::map<std::string, int>& counts) {
    const std::string& k = node.kind();
    if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "Lambda") return;
    if (k == "Assign") {
        for (const AstValue& tv : node.list("targets")) {
            if (!tv.is_node()) continue;
            std::string field_name;
            if (is_self_final_field_target(tv.as_node(), receiver_name, final_fields, field_name)) {
                counts[field_name]++;
            }
        }
    } else if (k == "AugAssign") {
        if (const AstNode* target = node.child("target")) {
            std::string field_name;
            if (is_self_final_field_target(*target, receiver_name, final_fields, field_name)) {
                counts[field_name]++;
            }
        }
    }
    for (const auto& [field_name, value] : node.fields()) {
        (void)field_name;
        if (value.is_node()) {
            collect_self_final_field_writes(value.as_node(), receiver_name, final_fields, counts);
        } else if (value.is_list()) {
            for (const AstValue& v : value.as_list()) {
                if (v.is_node()) collect_self_final_field_writes(v.as_node(), receiver_name, final_fields, counts);
            }
        }
    }
}

const AstNode* find_class_def_ast(const AstNode& module_ast, const std::string& class_name) {
    for (const AstValue& item : module_ast.list("body")) {
        if (!item.is_node()) continue;
        const AstNode& node = item.as_node();
        if (node.kind() == "ClassDef" && node.string_field("name").value_or("") == class_name) {
            return &node;
        }
    }
    return nullptr;
}

void check_final_fields_not_violated(const ModuleOutline& outline, DiagnosticSink& diagnostics) {
    for (const ClassDecl& cls : outline.classes) {
        std::set<std::string> final_fields;
        for (const Field& f : cls.fields) {
            if (f.is_final) final_fields.insert(f.name);
        }
        if (final_fields.empty()) continue;

        const AstNode* class_ast = find_class_def_ast(outline.ast, cls.name);
        if (class_ast == nullptr) continue;

        for (const AstValue& item : class_ast->list("body")) {
            if (!item.is_node()) continue;
            const AstNode& member = item.as_node();
            if (member.kind() != "FunctionDef" && member.kind() != "AsyncFunctionDef") continue;
            std::string method_name = member.string_field("name").value_or("");

            // A @staticmethod has no receiver at all -- find its FunctionSig
            // (already decorator-classified by outline.cpp) to avoid treating
            // an ordinary first parameter as if it were self/cls.
            bool is_static = false;
            for (const FunctionSig& m : cls.methods) {
                if (m.name == method_name) {
                    is_static = m.is_static;
                    break;
                }
            }
            std::string receiver_name;
            if (!is_static) {
                if (const AstNode* args_node = member.child("args")) {
                    for (const char* field_name : {"posonlyargs", "args"}) {
                        for (const AstValue& v : args_node->list(field_name)) {
                            if (!v.is_node()) continue;
                            receiver_name = v.as_node().string_field("arg").value_or("");
                            break;
                        }
                        if (!receiver_name.empty()) break;
                    }
                }
            }

            std::map<std::string, int> writes;
            for (const AstValue& stmt : member.list("body")) {
                if (stmt.is_node()) collect_self_final_field_writes(stmt.as_node(), receiver_name, final_fields, writes);
            }
            for (const auto& [field_name, count] : writes) {
                if (method_name != "__init__") {
                    diagnostics.emplace_back(Severity::Error, Stage::Check,
                                              "cannot assign to Final field '" + field_name +
                                                  "' outside of '__init__'",
                                              member.span());
                } else if (count > 1) {
                    diagnostics.emplace_back(
                        Severity::Error, Stage::Check,
                        "Final field '" + field_name + "' is assigned more than once in '__init__'", member.span());
                }
            }
        }
    }
}

// True iff `stmt` is an expression statement whose whole value is a
// `super().__init__(...)` call (mirrors outline.cpp's ast_is_super_init_call
// and emit_source.cpp's is_super_init_call_stmt -- this codebase duplicates
// such small syntactic predicates per pipeline stage rather than sharing a
// header between the frontend, sema and codegen).
bool is_super_init_stmt(const AstNode& stmt) {
    if (stmt.kind() != "Expr") return false;
    const AstNode* call = stmt.child("value");
    if (call == nullptr || call->kind() != "Call") return false;
    const AstNode* func = call->child("func");
    if (func == nullptr || func->kind() != "Attribute") return false;
    if (func->string_field("attr").value_or("") != "__init__") return false;
    const AstNode* base = func->child("value");
    if (base == nullptr || base->kind() != "Call") return false;
    const AstNode* base_func = base->child("func");
    return base_func != nullptr && base_func->kind() == "Name" &&
           base_func->string_field("id").value_or("") == "super";
}

// Rule: a root class's `super().__init__()` reaches `object.__init__`, which
// takes no arguments and does nothing. The call itself is simply dropped
// (emit_source.cpp's ExprStmt case); passing it an argument is the same
// TypeError CPython raises, reported statically here.
//
// Nothing constrains where `super().__init__(...)` may appear otherwise: it
// lowers to an ordinary qualified `Base::__init__(...)` call emitted in place
// (classes-inheritance.md §4a), so it may sit inside a branch or a loop, run
// more than once, or follow any statement at all.
void check_root_super_init_args(const ModuleOutline& outline, DiagnosticSink& diagnostics) {
    for (const ClassDecl& cls : outline.classes) {
        if (!cls.bases.empty()) continue;
        const AstNode* class_ast = find_class_def_ast(outline.ast, cls.name);
        if (class_ast == nullptr) continue;
        for (const AstValue& item : class_ast->list("body")) {
            if (!item.is_node()) continue;
            const AstNode& member = item.as_node();
            if (member.kind() != "FunctionDef" && member.kind() != "AsyncFunctionDef") continue;
            if (member.string_field("name").value_or("") != "__init__") continue;
            for (const AstValue& stmt : member.list("body")) {
                if (!stmt.is_node() || !is_super_init_stmt(stmt.as_node())) continue;
                const AstNode* call = stmt.as_node().child("value");
                if (call == nullptr) continue;
                if (call->list("args").empty() && call->list("keywords").empty()) continue;
                diagnostics.emplace_back(Severity::Error, Stage::Check,
                                          "'object.__init__()' takes no arguments -- class '" + cls.name +
                                              "' has no base class to forward them to",
                                          stmt.as_node().span());
            }
        }
    }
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

void check_enum_declaration(const ModuleOutline& outline, TypeResolver& resolver, DiagnosticSink& diagnostics) {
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

// A class of `own` or of one of its imports, by (module, name).
const ClassInterface* find_any_class(const TypeId& id, const ResolvedInterface& own,
                                     const std::map<std::string, ResolvedInterface>& imports) {
    const ResolvedInterface* iface = &own;
    if (id.module != own.dotted_name) {
        auto it = imports.find(id.module);
        if (it == imports.end()) return nullptr;
        iface = &it->second;
    }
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
    const AstNode* func = value.child("func");
    if (func != nullptr && func->kind() == "Subscript") func = func->child("value");
    if (func == nullptr || func->kind() != "Name") return std::nullopt;
    std::string name = func->string_field("id").value_or("");
    std::optional<SymbolEntry> sym = resolve_symbol(name, own);
    if (sym.has_value()) {
        if ((sym->module.empty() || sym->module == "builtins") && is_mutable_builtin_name(sym->name)) return sym->name;
        const ClassInterface* ci = find_any_class(TypeId{sym->module, sym->name, {}}, own, imports);
        if (ci != nullptr && dataclass_hash_action(*ci) == DataclassHashAction::Unhashable) return sym->name;
        return std::nullopt;
    }
    if (is_mutable_builtin_name(name)) return name;
    return std::nullopt;
}

bool has_method(const ClassInterface& ci, const std::string& name) {
    return std::any_of(ci.methods.begin(), ci.methods.end(),
                       [&](const ResolvedFunction& m) { return m.name == name; });
}

void check_field_call(const ClassDecl& cls, const Field& field, const ResolvedInterface& own,
                      DiagnosticSink& diagnostics) {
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
    for (const AstValue& kw_value : call.list("keywords")) {
        if (!kw_value.is_node()) continue;
        std::string name = kw_value.as_node().string_field("arg").value_or("");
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
    bool callable_shape = false;
    if (factory.kind() == "Lambda") {
        const AstNode* args = factory.child("args");
        callable_shape = args == nullptr || (args->list("args").empty() && args->list("posonlyargs").empty() &&
                                             args->list("kwonlyargs").empty() && args->child("vararg") == nullptr &&
                                             args->child("kwarg") == nullptr);
    } else if (factory.kind() == "Name") {
        std::string name = factory.string_field("id").value_or("");
        std::optional<SymbolEntry> sym = resolve_symbol(name, own);
        callable_shape = sym.has_value() || is_mutable_builtin_name(name);
    }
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
    const AstNode* name_node = func.kind() == "Attribute" ? func.child("value") : &func;
    if (name_node == nullptr || name_node->kind() != "Name") return std::nullopt;
    std::optional<SymbolEntry> sym = resolve_symbol(name_node->string_field("id").value_or(""), own);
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
    const ResolvedInterface* iface = sym->module == own.dotted_name ? &own : nullptr;
    if (iface == nullptr) {
        auto it = imports.find(sym->module);
        if (it == imports.end()) return std::nullopt;
        iface = &it->second;
    }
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
        const AstNode* func = node.child("func");
        std::optional<std::vector<ResolvedParam>> params =
            func != nullptr ? default_call_params(*func, own, imports) : std::nullopt;
        if (!params.has_value()) {
            error("calls with keyword arguments something this compiler cannot bind them to; call a class, a "
                  "function or a static method of a non-generic class, or pass the arguments positionally");
            return;
        }
        for (const AstValue& kw_value : node.list("keywords")) {
            if (!kw_value.is_node()) continue;
            std::string name = kw_value.as_node().string_field("arg").value_or("");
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
    for (const auto& [name, value] : node.fields()) {
        (void)name;
        if (value.is_node()) check_default_expr(value.as_node(), owner, span, own, imports, diagnostics);
        if (!value.is_list()) continue;
        for (const AstValue& item : value.as_list()) {
            if (item.is_node()) check_default_expr(item.as_node(), owner, span, own, imports, diagnostics);
        }
    }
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
                if (const AstNode* body = f.default_factory->child("body")) {
                    check_default_expr(*body, "field '" + cls.name + "." + f.name + "'", f.span, own, imports,
                                       diagnostics);
                }
            }
        }
    }
}

// The Python spelling of a final builtin class (collections.md §4a), or nullopt for any other base.
std::optional<std::string> final_builtin_name(const TypeId& base) {
    if (base.module != "builtins") return std::nullopt;
    static const std::map<std::string, std::string> python_names = {
        {"list", "list"}, {"dict", "dict"}, {"_OrderedDict", "OrderedDict"}, {"set", "set"},
        {"frozenset", "frozenset"}, {"_VarTuple", "tuple"}, {"str", "str"}, {"bytes", "bytes"},
        {"bytearray", "bytearray"}};
    auto it = python_names.find(base.name);
    if (it == python_names.end()) return std::nullopt;
    return it->second;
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

// A base method `m` is a virtual slot an own method of the same shape overrides (not a static, a member
// template, or a value type's non-virtual member).
bool is_virtual_slot(const ClassInterface& base, const ResolvedFunction& m) {
    return !base.is_value_type && !m.is_static && !m.is_classmethod && m.type_params.empty() &&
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
        if (!is_virtual_slot(ci, m) || emits_noexcept(m) || m.name.rfind("__natpy_get_", 0) == 0) continue;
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
        if (m.name == "__init__" || m.name == "__new__" || m.name.rfind("__natpy_", 0) == 0) continue;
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

// Rule: a @final class has no subclass, and a @final method is overridden by no class below it --
// checked on resolved bases, so a subscripted (`Box[int]`), module-qualified (`m.Base`), aliased
// or implicitly-imported builtin base is covered exactly like a bare name.
// `class C(Mix, I)` where the unrelated `Mix` implements `I`'s abstract `f`: the two are separate C++ virtuals, so
// `C` itself has to say that one is the other.
static void check_abstract_met_sideways(const ClassDecl& cls, const ClassInterface& ci, const ClassLookup& lookup,
                                        DiagnosticSink& diagnostics) {
    if (ci.bases.size() < 2) return;
    const std::vector<TypeId> mro = class_mro(ci.id, lookup);
    std::map<std::string, const ClassInterface*> first;
    for (const TypeId& id : mro) {
        const ClassInterface* owner = lookup(id);
        if (owner == nullptr) continue;
        for (const ResolvedFunction& m : owner->methods) {
            auto [it, fresh] = first.emplace(m.name, owner);
            if (fresh || !m.is_abstract || it->second == &ci) continue;
            const std::vector<TypeId> above = class_mro(it->second->id, lookup);
            const bool related = std::any_of(above.begin(), above.end(), [&](const TypeId& a) {
                return a.module == owner->id.module && a.name == owner->id.name;
            });
            if (related) continue;
            const ResolvedFunction* impl = nullptr;
            for (const ResolvedFunction& c : it->second->methods) {
                if (c.name == m.name) impl = &c;
            }
            if (impl == nullptr || impl->is_abstract) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "class '" + cls.name + "' takes the abstract method '" + m.name + "' of '" +
                                         owner->name + "' from '" + it->second->name +
                                         "', which does not derive from it: define '" + m.name + "' in '" + cls.name +
                                         "' and call '" + it->second->name + "." + m.name + "(self, ...)' there",
                                     cls.span);
        }
    }
}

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
        auto ci_it = own.classes.find(cls.name);
        if (ci_it == own.classes.end()) continue;
        const ClassInterface& ci = ci_it->second;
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
        check_noexcept_overrides(cls, ci, lookup, diagnostics);
        check_static_instance_mixing(cls, ci, lookup, diagnostics);
        check_abstract_met_sideways(cls, ci, lookup, diagnostics);
        check_iterator_protocol(cls, ci, lookup, diagnostics);
    }
}


namespace {

// The reason a `@__inline__` definition cannot be spelled in the header, or empty when it can.
std::string inline_rejection(const FunctionSig& fn, const ClassInterface* ci) {
    if (!fn.decorator_apps.empty()) return "a user decorator wraps it into a function emitted in the .cpp";
    if (fn.is_lru_cached) return "an @lru_cache function keeps its cache in the .cpp";
    if (fn.is_generator) return "a generator is a coroutine whose frame the .cpp owns";
    if (fn.is_overload) return "an @overload stub has no body; mark the implementation instead";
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

void check_inline_members(const ModuleOutline& outline, const ResolvedInterface& own, DiagnosticSink& diagnostics) {
    for (const FunctionSig& fn : outline.functions) {
        if (!fn.is_inline || !fn.type_params.empty()) continue;  // a generic is header-only already
        std::string why = inline_rejection(fn, nullptr);
        if (why.empty()) continue;
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "'" + fn.name + "' cannot be @__inline__: " + why +
                                     " (@__inline__ defines the function in the module's header)",
                                 fn.span);
    }
    for (const ClassDecl& cls : outline.classes) {
        auto it = own.classes.find(cls.name);
        if (it == own.classes.end() || !it->second.type_params.empty()) continue;
        for (const FunctionSig& fn : cls.methods) {
            if (!fn.is_inline || !fn.type_params.empty()) continue;
            std::string why = inline_rejection(fn, &it->second);
            if (why.empty()) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "method '" + cls.name + "." + fn.name + "' cannot be @__inline__: " + why +
                                         " (@__inline__ defines the method in the module's header)",
                                     fn.span);
        }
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
        const std::string kind = m.value != nullptr ? m.value->kind() : "";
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
            if (field.field_call != nullptr) check_field_call(cls, field, own, diagnostics);
        }
        auto ci_it = own.classes.find(cls.name);
        if (ci_it != own.classes.end()) {
            check_field_shadows_base_property(cls, ci_it->second, own, already_resolved_imports, diagnostics);
            check_class_body_assignments(cls, ci_it->second, diagnostics);
        }
        // The dunders CPython calls implicitly from its class-creation, attribute-lookup and pickle machinery
        // (dunder-methods.md §11-12): NatPy has none of that machinery, so a definition would never be called
        // where CPython calls it -- rejected rather than silently ignored.
        static const std::set<std::string> kNeverCalledDunders = {
            "__init_subclass__", "__set_name__", "__getattr__", "__getattribute__", "__setattr__",
            "__delattr__", "__dir__", "__class_getitem__", "__mro_entries__", "__reduce__", "__reduce_ex__",
            "__getnewargs__", "__getnewargs_ex__", "__getstate__", "__setstate__"};
        for (const FunctionSig& m : cls.methods) {
            if (kNeverCalledDunders.count(m.name) == 0) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "'" + cls.name + "." + m.name + "' would never be called: CPython calls '" +
                                         m.name + "' from its dynamic class-creation, attribute-lookup or pickle "
                                         "machinery, which NatPy's statically resolved classes do not have "
                                         "(dunder-methods.md §11-12)",
                                     m.span);
        }
        if (!cls.dataclass.present || ci_it == own.classes.end()) continue;
        const ClassInterface& ci = ci_it->second;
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
            if (natpy::codegen::cpp_safe_identifier(tp.name) == tp.name) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "type parameter '" + tp.name +
                                         "' is a reserved word in C++, which NatPy compiles to; rename it",
                                     span);
        }
    };
    for (const ClassDecl& cls : outline.classes) {
        if (natpy::codegen::cpp_safe_identifier(cls.name) != cls.name) {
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

void validate_module(const ModuleOutline& outline, TypeResolver& resolver,
                      const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                      DiagnosticSink& diagnostics) {
    check_value_type_inheritance(outline, resolver, diagnostics);
    check_value_type_no_override(outline, resolver, already_resolved_imports, diagnostics);
    check_value_type_init_false(outline, diagnostics);
    check_value_type_property_getter_only(outline, diagnostics);
    check_enum_declaration(outline, resolver, diagnostics);
    check_enum_kind_method_params(outline, resolver, diagnostics);
    check_final_fields_not_violated(outline, diagnostics);
    check_root_super_init_args(outline, diagnostics);
    check_all_functions(outline, resolver, diagnostics);
    check_cpp_reserved_names(outline, diagnostics);
}

}  // namespace natpy::sema
