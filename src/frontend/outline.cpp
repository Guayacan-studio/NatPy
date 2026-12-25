#include "outline.h"

#include "canonical_markers.h"
#include "desugar_enum_cls.h"
#include "desugar_literal.h"

#include <algorithm>
#include <functional>
#include <set>
#include <sstream>

namespace natpy::frontend {

using natpy::diagnostics::Diagnostic;
using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;

namespace {

// ---- small AST-reading helpers ----------------------------------------

std::string get_id(const AstNode& node) { return node.string_field("id").value_or(""); }

// Matches a bare `@name` (Name node) or a called `@name(...)` (Call node
// whose func is a Name). A compiler marker reaches here under its one canonical spelling, however the source
// spelled it (canonical_markers.h).
bool decorator_name_is(const AstNode& decorator, const std::string& name) {
    if (decorator.kind() == "Name") {
        return get_id(decorator) == name;
    }
    if (decorator.kind() == "Call") {
        const AstNode* func = decorator.child("func");
        if (func != nullptr && func->kind() == "Name") {
            return get_id(*func) == name;
        }
    }
    return false;
}

// The final callee component of a `@name`, `@name(...)`, `@module.name`, or
// `@module.name(...)` decorator. S4 uses the enclosing AST to resolve whether
// an Attribute callee is actually an imported module binding.
std::optional<std::string> decorator_callee_name(const AstNode& decorator) {
    const AstNode* callee = &decorator;
    if (decorator.kind() == "Call") callee = decorator.child("func");
    if (callee == nullptr) return std::nullopt;
    if (callee->kind() == "Name") return get_id(*callee);
    if (callee->kind() == "Attribute") return callee->string_field("attr");
    return std::nullopt;
}

// The compiler-recognized decorator names that S2 folds into FunctionSig
// flags / ClassDecl metadata. A same-module function named like one of these
// is *not* collected as a custom-decorator template candidate; the recognized
// handling wins (matching the pre-existing behavior when a fixture shadows a
// builtin/typing decorator name).
bool is_recognized_compiler_decorator(const std::string& name) {
    return name == "property" || name == "staticmethod" || name == "classmethod" ||
           name == "overload" || name == "abstractmethod" || name == "final" ||
           name == "__inline__" || name == "__noexcept__" || name == "__opaque_body__" ||
           name == "__instantiate__" || name == "lru_cache" || name == "cache";
}

// Extracts a custom decorator application from an AST node when its callee is
// a local/imported function candidate. Qualified module bindings are retained
// so S4 can resolve the decorator against the imported interface.
std::optional<DecoratorApplication> extract_decorator_application(
    const AstNode& decorator, const std::set<std::string>& module_fn_names,
    const std::map<std::string, std::string>& module_bindings) {
    std::optional<std::string> callee = decorator_callee_name(decorator);
    if (!callee.has_value() || callee->empty()) return std::nullopt;
    if (is_recognized_compiler_decorator(*callee)) return std::nullopt;

    DecoratorApplication app;
    app.name = *callee;
    app.span = decorator.span();
    const AstNode* callee_node = &decorator;
    if (decorator.kind() == "Call") callee_node = decorator.child("func");
    if (callee_node != nullptr && callee_node->kind() == "Attribute") {
        const AstNode* base = callee_node->child("value");
        if (base == nullptr || base->kind() != "Name") return std::nullopt;
        auto module_it = module_bindings.find(get_id(*base));
        if (module_it == module_bindings.end()) return std::nullopt;
        app.module = module_it->second;
        app.name = callee_node->string_field("attr").value_or("");
    } else if (module_fn_names.count(*callee) == 0) {
        return std::nullopt;
    }
    if (decorator.kind() == "Call") {
        for (const AstValue& a_value : decorator.list("args")) {
            if (!a_value.is_node()) continue;
            const AstNode& a = a_value.as_node();
            DecoratorArg arg;
            arg.value = &a;
            arg.span = a.span();
            app.args.push_back(std::move(arg));
        }
        for (const AstValue& kw_value : decorator.list("keywords")) {
            if (!kw_value.is_node()) continue;
            const AstNode& kw = kw_value.as_node();
            DecoratorArg arg;
            arg.name = kw.string_field("arg");
            arg.value = kw.child("value");
            arg.span = kw.span();
            app.args.push_back(std::move(arg));
        }
    }
    return app;
}

// Collects the custom decorator applications of a function/method's
// decorator_list (function-decorators.md §3) into `out`, outermost first.
// Best-effort per S2's charter: applications are recorded only when their
// callee is a local/imported binding; S4 performs the contract validation.
void collect_decorator_apps(const AstNode& func_def, const std::set<std::string>& module_fn_names,
                            const std::map<std::string, std::string>& module_bindings,
                            std::vector<DecoratorApplication>& out) {
    for (const AstValue& deco_value : func_def.list("decorator_list")) {
        if (!deco_value.is_node()) continue;
        const AstNode* base = deco_value.as_node().kind() == "Attribute" ? deco_value.as_node().child("value") : nullptr;
        // `@x.setter` on `x` is the property's, also where an imported module is called `x`.
        if (base != nullptr && base->kind() == "Name" && get_id(*base) == func_def.string_field("name").value_or("")) continue;
        std::optional<DecoratorApplication> app =
            extract_decorator_application(deco_value.as_node(), module_fn_names, module_bindings);
        if (app.has_value()) out.push_back(std::move(*app));
    }
}

std::optional<bool> constant_bool(const AstNode& node) {
    if (node.kind() != "Constant") {
        return std::nullopt;
    }
    return node.bool_field("value");
}

std::optional<std::string> constant_string(const AstNode& node) {
    if (node.kind() != "Constant") {
        return std::nullopt;
    }
    return node.string_field("value");
}

// `@__cpp_include__("header.h"[, undef_capture={"SYMBOL": int, ...}])`:
// reads the single positional string-literal argument off the decorator
// Call node, plus the optional `undef_capture` keyword's dict literal.
// Best-effort per S2's charter -- a malformed call (no args, non-string
// header, a non-dict `undef_capture`, a capture value that isn't a bare
// `int`/`float`/`bool` Name or a literal `None`) just drops the
// unparseable piece (the whole decorator, or just the one malformed
// capture entry) rather than erroring here (S4/S5 own real validation).
std::optional<CppIncludeSpec> interpret_cpp_include_decorator(const AstNode& decorator) {
    if (decorator.kind() != "Call") return std::nullopt;
    const std::vector<AstValue>& args = decorator.list("args");
    if (args.empty() || !args[0].is_node()) return std::nullopt;
    std::optional<std::string> header = constant_string(args[0].as_node());
    if (!header.has_value()) return std::nullopt;
    CppIncludeSpec spec;
    spec.header = *header;
    for (const AstValue& kw_value : decorator.list("keywords")) {
        if (!kw_value.is_node()) continue;
        const AstNode& kw = kw_value.as_node();
        std::string kw_name = kw.string_field("arg").value_or("");
        if (kw_name == "cpp_only") {
            const AstNode* value_node = kw.child("value");
            std::optional<bool> b = value_node != nullptr ? constant_bool(*value_node) : std::nullopt;
            if (b.has_value()) spec.cpp_only = *b;
            continue;
        }
        if (kw_name != "undef_capture") continue;
        const AstNode* dict_node = kw.child("value");
        if (dict_node == nullptr || dict_node->kind() != "Dict") continue;
        const std::vector<AstValue>& keys = dict_node->list("keys");
        const std::vector<AstValue>& values = dict_node->list("values");
        for (size_t i = 0; i < keys.size() && i < values.size(); ++i) {
            if (!keys[i].is_node() || !values[i].is_node()) continue;
            std::optional<std::string> symbol = constant_string(keys[i].as_node());
            if (!symbol.has_value() || symbol->empty()) continue;
            const AstNode& value_node = values[i].as_node();
            CppIncludeCapture capture;
            capture.symbol = *symbol;
            if (is_none_literal(value_node)) {
                // A bare `None` literal: "just undef, no accessor".
                capture.cpp_type = std::nullopt;
            } else if (value_node.kind() == "Name") {
                std::string type_name = get_id(value_node);
                if (type_name != "int" && type_name != "float" && type_name != "bool") continue;
                capture.cpp_type = type_name;
            } else {
                continue;
            }
            spec.undef_capture.push_back(std::move(capture));
        }
    }
    return spec;
}

DataclassInfo interpret_dataclass_decorator(const AstNode& decorator, DiagnosticSink& diagnostics) {
    DataclassInfo info;
    info.present = true;
    info.frozen = false;  // dataclass's own defaults
    info.eq = true;
    info.order = false;
    info.init = true;
    if (decorator.kind() != "Call") {
        return info;  // bare `@dataclass`
    }
    auto error = [&](const std::string& message, const SourceSpan& span) {
        diagnostics.emplace_back(Severity::Error, Stage::Outline, message + " (classes-inheritance.md §5)", span);
    };
    if (!decorator.list("args").empty()) error("@dataclass takes keyword options only", decorator.span());
    for (const AstValue& kw_value : decorator.list("keywords")) {
        if (!kw_value.is_node()) continue;
        const AstNode& kw = kw_value.as_node();
        std::optional<std::string> arg_name = kw.string_field("arg");
        const AstNode* value = kw.child("value");
        std::optional<bool> b = value != nullptr ? constant_bool(*value) : std::nullopt;
        if (!arg_name.has_value() || !b.has_value()) {
            error("@dataclass option '" + arg_name.value_or("**") + "' must be a literal True or False", kw.span());
            continue;
        }
        if (*arg_name == "frozen") {
            info.frozen = *b;
        } else if (*arg_name == "eq") {
            info.eq = *b;
        } else if (*arg_name == "order") {
            info.order = *b;
        } else if (*arg_name == "unsafe_hash") {
            info.unsafe_hash = *b;
        } else if (*arg_name == "init") {
            info.init = *b;
        } else if (*arg_name == "repr") {
            info.repr = *b;
        } else if (*arg_name == "match_args" || *arg_name == "kw_only" || *arg_name == "slots" ||
                   *arg_name == "weakref_slot") {
            const bool is_default = *b == (*arg_name == "match_args");
            if (!is_default) {
                error("@dataclass option '" + *arg_name + "=" + (*b ? "True" : "False") + "' is not supported", kw.span());
            }
        } else {
            error("@dataclass has no option '" + *arg_name + "'", kw.span());
        }
    }
    return info;
}

// A class-body annotated assignment's `dataclasses.field(...)` (canonical_markers.h).
bool is_dataclass_field_call(const AstNode& value) {
    return value.kind() == "Call" && decorator_name_is(value, kDataclassFieldMarker);
}

// Reads the `field(...)` options that shape the generated methods; every other option is left
// for validate.cpp's check_field_call to accept or reject.
void interpret_dataclass_field_call(const AstNode& call, Field& field) {
    field.field_call = &call;
    field.default_expr = nullptr;
    field.has_default = false;
    for (const AstValue& kw_value : call.list("keywords")) {
        if (!kw_value.is_node()) continue;
        const AstNode& kw = kw_value.as_node();
        std::string name = kw.string_field("arg").value_or("");
        const AstNode* value = kw.child("value");
        if (value == nullptr) continue;
        if (name == "default") {
            field.default_expr = value;
            field.has_default = true;
        } else if (name == "default_factory") {
            field.default_factory = value;
            field.has_default = true;
        } else if (name == "compare") {
            if (std::optional<bool> b = constant_bool(*value)) field.compare = *b;
        } else if (name == "repr") {
            if (std::optional<bool> b = constant_bool(*value)) field.repr = *b;
        } else if (name == "init") {
            if (std::optional<bool> b = constant_bool(*value)) field.init = *b;
        } else if (name == "hash") {
            if (std::optional<bool> b = constant_bool(*value)) field.hash = *b;
        }
    }
}

// ---- parameters ---------------------------------------------------------

void append_params(const AstNode& arguments, ParamKind kind, const std::string& field_name,
                    std::vector<Param>& out) {
    for (const AstValue& value : arguments.list(field_name)) {
        if (!value.is_node()) continue;
        const AstNode& arg = value.as_node();
        Param p;
        p.name = arg.string_field("arg").value_or("");
        p.kind = kind;
        p.type = arg.child("annotation");
        p.span = arg.span();
        out.push_back(std::move(p));
    }
}

// `defaults` is a single list applying to the trailing suffix of
// (posonlyargs ++ args) combined; `kw_defaults` is parallel to kwonlyargs,
// with `null` entries for kw-only params that have no default.
void attach_positional_defaults(const AstNode& arguments, std::vector<Param>& combined) {
    const std::vector<AstValue>& defaults = arguments.list("defaults");
    size_t n = combined.size();
    size_t d = defaults.size();
    for (size_t i = 0; i < d; ++i) {
        size_t param_index = n - d + i;
        if (param_index >= n) continue;
        const AstValue& def = defaults[i];
        Param& p = combined[param_index];
        p.has_default = true;
        p.default_expr = def.is_node() ? &def.as_node() : nullptr;
    }
}

void attach_kwonly_defaults(const AstNode& arguments, std::vector<Param>& kwonly_params) {
    const std::vector<AstValue>& kw_defaults = arguments.list("kw_defaults");
    for (size_t i = 0; i < kw_defaults.size() && i < kwonly_params.size(); ++i) {
        const AstValue& def = kw_defaults[i];
        if (def.is_null()) continue;  // no default for this kw-only param
        Param& p = kwonly_params[i];
        p.has_default = true;
        p.default_expr = def.is_node() ? &def.as_node() : nullptr;
    }
}

std::vector<Param> extract_params(const AstNode& arguments) {
    std::vector<Param> posonly;
    std::vector<Param> normal;
    std::vector<Param> kwonly;
    append_params(arguments, ParamKind::PositionalOnly, "posonlyargs", posonly);
    append_params(arguments, ParamKind::PositionalOrKeyword, "args", normal);
    append_params(arguments, ParamKind::KeywordOnly, "kwonlyargs", kwonly);

    std::vector<Param> combined = posonly;
    combined.insert(combined.end(), normal.begin(), normal.end());
    attach_positional_defaults(arguments, combined);
    for (size_t i = 0; i < posonly.size(); ++i) posonly[i] = combined[i];
    for (size_t i = 0; i < normal.size(); ++i) normal[i] = combined[posonly.size() + i];

    attach_kwonly_defaults(arguments, kwonly);

    std::vector<Param> result;
    result.reserve(posonly.size() + normal.size() + kwonly.size() + 2);
    for (Param& p : posonly) result.push_back(std::move(p));
    for (Param& p : normal) result.push_back(std::move(p));
    if (const AstNode* vararg = arguments.child("vararg")) {
        Param p;
        p.name = vararg->string_field("arg").value_or("");
        p.kind = ParamKind::VarArg;
        p.type = vararg->child("annotation");
        p.span = vararg->span();
        result.push_back(std::move(p));
    }
    for (Param& p : kwonly) result.push_back(std::move(p));
    if (const AstNode* kwarg = arguments.child("kwarg")) {
        Param p;
        p.name = kwarg->string_field("arg").value_or("");
        p.kind = ParamKind::KwArg;
        p.type = kwarg->child("annotation");
        p.span = kwarg->span();
        result.push_back(std::move(p));
    }
    return result;
}

// ---- functions / classes / imports / module vars -----------------------

// PEP 695 bracketed type parameters (`class Box[T]:` / `def first[T](...)`):
// CPython 3.14's AST represents each entry of a ClassDef's/FunctionDef's
// `type_params` list as a `TypeVar` node with a `name` string field plus
// `bound`/`default_value` (each an unresolved type expression, or absent),
// per generics.md's "Resolved" section on bounded/defaulted type parameters.
std::vector<TypeParamInfo> extract_type_params(const AstNode& def_node) {
    std::vector<TypeParamInfo> params;
    for (const AstValue& v : def_node.list("type_params")) {
        if (!v.is_node()) continue;
        const AstNode& tp = v.as_node();
        if (tp.kind() != "TypeVar") continue;  // ParamSpec/TypeVarTuple: not in scope
        std::optional<std::string> name = tp.string_field("name");
        if (!name.has_value()) continue;
        TypeParamInfo info;
        info.name = *name;
        const AstNode* bound = tp.child("bound");
        if (bound != nullptr && bound->kind() == "Tuple") {
            for (const AstValue& elt : bound->list("elts")) {
                if (elt.is_node()) info.constraints.push_back(&elt.as_node());
            }
        } else {
            info.bound = bound;
        }
        info.default_value = tp.child("default_value");
        params.push_back(std::move(info));
    }
    return params;
}

// Generator-ness detection (FunctionSig::is_generator, control-flow.md §3):
// a generic recursive walk over any AstNode's fields, true as soon as a
// `Yield`/`YieldFrom` node is found -- stopping at (not descending into) a
// nested `FunctionDef`/`AsyncFunctionDef`/`Lambda`, since a nested
// function's own `yield` makes *that* function a generator, not the one
// being walked. Generic rather than a hand-written per-statement-kind walk
// (mirrors ast.h's own "one generic shape, not ~100 hand-written node
// classes" rationale) since a `yield` can be nested arbitrarily deep inside
// any expression/statement shape this compiler does or doesn't otherwise
// model (a comprehension's filter, a call argument, ...).
bool subtree_contains_yield(const AstNode& node) {
    const std::string& k = node.kind();
    if (k == "Yield" || k == "YieldFrom") return true;
    if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "Lambda") return false;
    for (const auto& [field_name, value] : node.fields()) {
        (void)field_name;
        if (value.is_node()) {
            if (subtree_contains_yield(value.as_node())) return true;
        } else if (value.is_list()) {
            for (const AstValue& v : value.as_list()) {
                if (v.is_node() && subtree_contains_yield(v.as_node())) return true;
            }
        }
    }
    return false;
}

// FunctionSig::uses_cls_value: any occurrence of `cls` other than the receiver of a plain attribute read.
bool subtree_uses_cls_value(const AstNode& node, const std::string& cls, bool attribute_base = false) {
    const std::string& k = node.kind();
    if (k == "Name") return !attribute_base && node.string_field("id").value_or("") == cls;
    if (k == "Call") {
        const AstNode* func = node.child("func");
        if (func != nullptr && func->kind() == "Attribute") {
            const AstNode* base = func->child("value");
            if (base != nullptr && base->kind() == "Name" && base->string_field("id").value_or("") == cls) return true;
        }
    }
    for (const auto& [field_name, value] : node.fields()) {
        const bool base_slot = k == "Attribute" && field_name == "value";
        if (value.is_node()) {
            if (subtree_uses_cls_value(value.as_node(), cls, base_slot)) return true;
        } else if (value.is_list()) {
            for (const AstValue& v : value.as_list()) {
                if (v.is_node() && subtree_uses_cls_value(v.as_node(), cls)) return true;
            }
        }
    }
    return false;
}

// FunctionSig::super_calls: every `super().<name>` in `node`, not descending into a nested def or class.
void collect_super_calls(const AstNode& node, std::vector<std::string>& out) {
    const std::string& k = node.kind();
    if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "ClassDef") return;
    if (k == "Attribute") {
        const AstNode* value = node.child("value");
        const AstNode* func = value != nullptr && value->kind() == "Call" ? value->child("func") : nullptr;
        if (func != nullptr && func->kind() == "Name" && func->string_field("id").value_or("") == "super" &&
            value->list("args").empty()) {
            std::string attr = node.string_field("attr").value_or("");
            if (std::find(out.begin(), out.end(), attr) == out.end()) out.push_back(attr);
        }
    }
    for (const auto& [field_name, value] : node.fields()) {
        (void)field_name;
        if (value.is_node()) {
            collect_super_calls(value.as_node(), out);
        } else if (value.is_list()) {
            for (const AstValue& v : value.as_list()) {
                if (v.is_node()) collect_super_calls(v.as_node(), out);
            }
        }
    }
}

bool function_body_contains_yield(const AstNode& func_def) {
    for (const AstValue& v : func_def.list("body")) {
        if (v.is_node() && subtree_contains_yield(v.as_node())) return true;
    }
    return false;
}

// True iff `call` is syntactically `super().__init__(...)` -- mirrors
// emit_source.cpp's identical (TypedNode-based) is_super_init_call_stmt, but
// this one runs here at S2, directly over the raw AST, before any typing.
bool ast_is_super_init_call(const AstNode& call) {
    if (call.kind() != "Call") return false;
    const AstNode* func = call.child("func");
    if (func == nullptr || func->kind() != "Attribute") return false;
    if (func->string_field("attr").value_or("") != "__init__") return false;
    const AstNode* base = func->child("value");
    if (base == nullptr || base->kind() != "Call") return false;
    const AstNode* base_func = base->child("func");
    return base_func != nullptr && base_func->kind() == "Name" &&
           base_func->string_field("id").value_or("") == "super";
}

// Forward declaration: defined below (near collect_rebound_names, which it
// mirrors), used by extract_super_init_call_shape just below.
void collect_namedexpr_targets(const AstNode& node, std::vector<std::string>& out);

// SuperInitCallShape extraction (outline.h): the call is looked for at every
// top-level position of `__init__`, not just the first statement -- a
// docstring may precede it, and so may the field assignments a base
// initializer is sometimes written after (sema/validate.cpp's
// check_super_init_position is what rejects every other position).
std::optional<SuperInitCallShape> extract_super_init_call_shape(const AstNode& func_def) {
    const std::vector<AstValue>& body = func_def.list("body");
    const AstNode* call = nullptr;
    for (const AstValue& item : body) {
        if (!item.is_node()) continue;
        const AstNode& stmt = item.as_node();
        if (stmt.kind() != "Expr") continue;
        const AstNode* value = stmt.child("value");
        if (value == nullptr || !ast_is_super_init_call(*value)) continue;
        call = value;
        break;
    }
    if (call == nullptr) return std::nullopt;

    SuperInitCallShape shape;
    const std::vector<AstValue>& args = call->list("args");
    const std::vector<AstValue>& keywords = call->list("keywords");
    shape.is_bare = args.empty() && keywords.empty();
    for (const AstValue& av : args) {
        SuperInitCallShape::Arg a;
        if (av.is_node() && av.as_node().kind() == "Name") {
            a.name_ref = av.as_node().string_field("id").value_or("");
        }
        shape.args.push_back(std::move(a));
    }
    for (const AstValue& kv : keywords) {
        if (!kv.is_node()) continue;
        const AstNode& kw = kv.as_node();
        SuperInitCallShape::Arg a;
        a.keyword = kw.string_field("arg").value_or("");
        const AstNode* value = kw.child("value");
        if (value != nullptr && value->kind() == "Name") {
            a.name_ref = value->string_field("id").value_or("");
        }
        shape.args.push_back(std::move(a));
    }
    // walrus_target_names: scan every argument expression (positional, then
    // keyword values, matching `shape.args`'s own order) for a nested
    // `(name := value)` -- see collect_namedexpr_targets' own comment.
    for (const AstValue& av : args) {
        if (av.is_node()) collect_namedexpr_targets(av.as_node(), shape.walrus_target_names);
    }
    for (const AstValue& kv : keywords) {
        if (!kv.is_node()) continue;
        if (const AstNode* value = kv.as_node().child("value"); value != nullptr) {
            collect_namedexpr_targets(*value, shape.walrus_target_names);
        }
    }
    return shape;
}

// Rebound-name detection (Param::is_reassigned_in_body): a generic recursive
// walk mirroring subtree_contains_yield's own shape/rationale (generic over
// node fields, not a hand-written per-statement-kind walk, so it finds a
// rebind nested arbitrarily deep in `if`/`while`/`for`/`try` alike) -- stops
// at (does not descend into) a nested FunctionDef/AsyncFunctionDef/Lambda,
// since that introduces its own scope; a same-named rebind in there doesn't
// touch the outer parameter binding. Collects a bare-`Name` `Assign` target,
// an `AugAssign`/`AnnAssign` bare-`Name` target, and a `For` loop's bare-`Name`
// target -- the same rebind shapes collect_direct_rebind_targets
// (sema/checker.cpp) recognizes, but recursing into nested blocks (this one
// doesn't need checker.cpp's own single-statement-list-at-a-time restriction,
// since it only needs "does this rebind happen anywhere", not per-statement
// closure-capture diagnostics).
void collect_rebound_names(const AstNode& node, std::set<std::string>& out) {
    const std::string& k = node.kind();
    if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "Lambda") return;
    if (k == "Assign") {
        for (const AstValue& tv : node.list("targets")) {
            if (tv.is_node() && tv.as_node().kind() == "Name") {
                out.insert(tv.as_node().string_field("id").value_or(""));
            }
        }
    } else if (k == "AugAssign" || k == "AnnAssign") {
        if (const AstNode* t = node.child("target"); t != nullptr && t->kind() == "Name") {
            out.insert(t->string_field("id").value_or(""));
        }
    } else if (k == "For") {
        if (const AstNode* t = node.child("target"); t != nullptr && t->kind() == "Name") {
            out.insert(t->string_field("id").value_or(""));
        }
    } else if (k == "NamedExpr") {
        // `(name := value)` rebinds `name` in the enclosing function scope,
        // same as a plain Assign -- counts as a rebind for the same reason.
        if (const AstNode* t = node.child("target"); t != nullptr && t->kind() == "Name") {
            out.insert(t->string_field("id").value_or(""));
        }
    }
    for (const auto& [field_name, value] : node.fields()) {
        (void)field_name;
        if (value.is_node()) {
            collect_rebound_names(value.as_node(), out);
        } else if (value.is_list()) {
            for (const AstValue& v : value.as_list()) {
                if (v.is_node()) collect_rebound_names(v.as_node(), out);
            }
        }
    }
}

// NamedExpr-target detection (SuperInitCallShape::walrus_target_names): a
// generic recursive walk mirroring collect_rebound_names' own shape, but
// collecting only `(name := value)` targets, in encounter order (a
// std::vector, not a set -- order drives the delegating-constructor
// template-parameter/argument order in emit_header.cpp/emit_source.cpp).
// Stops at a nested FunctionDef/AsyncFunctionDef/Lambda for the same
// scoping reason collect_rebound_names does.
void collect_namedexpr_targets(const AstNode& node, std::vector<std::string>& out) {
    const std::string& k = node.kind();
    if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "Lambda") return;
    if (k == "NamedExpr") {
        if (const AstNode* t = node.child("target"); t != nullptr && t->kind() == "Name") {
            out.push_back(t->string_field("id").value_or(""));
        }
    }
    for (const auto& [field_name, value] : node.fields()) {
        (void)field_name;
        if (value.is_node()) {
            collect_namedexpr_targets(value.as_node(), out);
        } else if (value.is_list()) {
            for (const AstValue& v : value.as_list()) {
                if (v.is_node()) collect_namedexpr_targets(v.as_node(), out);
            }
        }
    }
}

std::set<std::string> function_body_rebound_names(const AstNode& func_def) {
    std::set<std::string> out;
    for (const AstValue& v : func_def.list("body")) {
        if (v.is_node()) collect_rebound_names(v.as_node(), out);
    }
    return out;
}

// The names a store target writes through in place (Param::is_mutated_in_body): the root `Name` of an
// attribute/subscript chain, and every bare `Name` bound inside an unpacking target.
void collect_written_target_roots(const AstNode& target, bool in_unpacking, std::set<std::string>& out) {
    const std::string& k = target.kind();
    if (k == "Name") {
        if (in_unpacking) out.insert(target.string_field("id").value_or(""));
    } else if (k == "Attribute" || k == "Subscript") {
        const AstNode* cur = &target;
        while (cur != nullptr && (cur->kind() == "Attribute" || cur->kind() == "Subscript")) cur = cur->child("value");
        if (cur != nullptr && cur->kind() == "Name") out.insert(cur->string_field("id").value_or(""));
    } else if (k == "Tuple" || k == "List") {
        for (const AstValue& e : target.list("elts")) {
            if (e.is_node()) collect_written_target_roots(e.as_node(), true, out);
        }
    } else if (k == "Starred") {
        if (const AstNode* v = target.child("value")) collect_written_target_roots(*v, true, out);
    }
}

// Mirrors collect_rebound_names' walk (and its stop at a nested scope), collecting
// collect_written_target_roots of every store target.
void collect_mutated_names(const AstNode& node, std::set<std::string>& out) {
    const std::string& k = node.kind();
    if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "Lambda" || k == "comprehension") return;
    if (k == "Assign" || k == "Delete") {
        for (const AstValue& tv : node.list("targets")) {
            if (tv.is_node()) collect_written_target_roots(tv.as_node(), false, out);
        }
    } else if (k == "AugAssign" || k == "AnnAssign" || k == "For" || k == "AsyncFor") {
        if (const AstNode* t = node.child("target")) collect_written_target_roots(*t, false, out);
    } else if (k == "withitem") {
        if (const AstNode* t = node.child("optional_vars")) collect_written_target_roots(*t, false, out);
    }
    for (const auto& [field_name, value] : node.fields()) {
        (void)field_name;
        if (value.is_node()) {
            collect_mutated_names(value.as_node(), out);
        } else if (value.is_list()) {
            for (const AstValue& v : value.as_list()) {
                if (v.is_node()) collect_mutated_names(v.as_node(), out);
            }
        }
    }
}

std::set<std::string> function_body_mutated_names(const AstNode& func_def) {
    std::set<std::string> out;
    for (const AstValue& v : func_def.list("body")) {
        if (v.is_node()) collect_mutated_names(v.as_node(), out);
    }
    return out;
}

// `@__noexcept__` (On), `@__noexcept__(True)` (On) or `@__noexcept__(False)` (Off).
void fold_noexcept_decorator(const AstNode& deco, FunctionSig& sig) {
    sig.noexcept_spec = NoexceptSpec::On;
    if (deco.kind() != "Call") return;
    const std::vector<AstValue>& args = deco.list("args");
    std::optional<bool> flag =
        args.size() == 1 && args[0].is_node() ? constant_bool(args[0].as_node()) : std::nullopt;
    if (!flag.has_value() || !deco.list("keywords").empty()) {
        sig.noexcept_malformed = true;
        return;
    }
    sig.noexcept_spec = *flag ? NoexceptSpec::On : NoexceptSpec::Off;
}

// `@lru_cache`, `@lru_cache(...)`, `@cache`: folds the decorator into `sig`'s lru-cache fields. Returns false when
// `deco` is not one of those.
bool fold_lru_cache_decorator(const AstNode& deco, FunctionSig& sig) {
    const AstNode* callee = deco.kind() == "Call" ? deco.child("func") : &deco;
    if (callee == nullptr || callee->kind() != "Name") return false;
    const std::string name = get_id(*callee);
    if (name != "lru_cache" && name != "cache") return false;
    sig.is_lru_cached = true;
    sig.lru_cache_maxsize = name == "cache" ? -1 : 128;
    if (deco.kind() != "Call") return true;
    if (name == "cache") {
        sig.lru_cache_malformed = true;  // `cache` takes no arguments
        return true;
    }
    auto set_maxsize = [&](const AstNode& value) {
        if (value.kind() == "Constant" && value.get("value") != nullptr && value.get("value")->is_int() &&
            value.get("value")->as_int() >= 0) {
            sig.lru_cache_maxsize = value.get("value")->as_int();
        } else if (is_none_literal(value)) {
            sig.lru_cache_maxsize = -1;
        } else {
            sig.lru_cache_malformed = true;
        }
    };
    const std::vector<AstValue>& args = deco.list("args");
    if (args.size() > 1) sig.lru_cache_malformed = true;
    if (!args.empty() && args[0].is_node()) set_maxsize(args[0].as_node());
    for (const AstValue& kw_value : deco.list("keywords")) {
        if (!kw_value.is_node()) continue;
        const AstNode& kw = kw_value.as_node();
        std::string arg = kw.string_field("arg").value_or("");
        const AstNode* value = kw.child("value");
        if (arg == "maxsize" && value != nullptr) {
            set_maxsize(*value);
        } else if (arg == "typed" && value != nullptr && constant_bool(*value) == std::optional<bool>(false)) {
            // the default; nothing to record
        } else {
            sig.lru_cache_malformed = true;
        }
    }
    return true;
}

FunctionSig extract_function_sig(const AstNode& func_def, const std::set<std::string>& module_fn_names,
                                 const std::map<std::string, std::string>& module_bindings) {
    FunctionSig sig;
    sig.name = func_def.string_field("name").value_or("");
    sig.span = func_def.span();
    if (const AstNode* args = func_def.child("args")) {
        sig.params = extract_params(*args);
    }
    {
        std::set<std::string> rebound = function_body_rebound_names(func_def);
        std::set<std::string> mutated = function_body_mutated_names(func_def);
        for (Param& p : sig.params) {
            p.is_reassigned_in_body = rebound.count(p.name) > 0;
            p.is_mutated_in_body = mutated.count(p.name) > 0;
        }
    }
    sig.return_type = func_def.child("returns");
    sig.is_generator = function_body_contains_yield(func_def);
    for (const AstValue& v : func_def.list("body")) {
        if (v.is_node()) collect_super_calls(v.as_node(), sig.super_calls);
    }
    if (sig.name == "__init__") {
        sig.super_init_call = extract_super_init_call_shape(func_def);
    }
    sig.type_params = extract_type_params(func_def);
    // Custom decorator applications (function-decorators.md §3): recorded
    // here, outermost first, for the S4/S5 pipeline to validate and lower.
    collect_decorator_apps(func_def, module_fn_names, module_bindings, sig.decorator_apps);
    // Property decorators (Phase B of the @property plan): a bare `@property`
    // (Name decorator) marks this method as the property's getter, and an
    // `@<name>.setter` / `@<name>.deleter` (Attribute decorator whose base is
    // a Name matching the method's own name) marks it as the setter/deleter.
    // Anything else (a decorator base naming a *different* method, or a
    // non-Name base) is ignored best-effort, per S2's charter. The rename
    // below happens after the loop so the decorator-base match compares
    // against the method's *original* (un-renamed) name.
    for (const AstValue& deco_value : func_def.list("decorator_list")) {
        if (!deco_value.is_node()) continue;
        const AstNode& deco = deco_value.as_node();
        if (decorator_name_is(deco, "property")) {
            sig.property_kind = PropertyKind::Getter;
        } else if (deco.kind() == "Attribute") {
            const AstNode* base = deco.child("value");
            std::string attr = deco.string_field("attr").value_or("");
            if (base != nullptr && base->kind() == "Name" && get_id(*base) == sig.name) {
                if (attr == "setter") {
                    sig.property_kind = PropertyKind::Setter;
                } else if (attr == "deleter") {
                    sig.property_kind = PropertyKind::Deleter;
                }
            }
        }
    }
    // A property method's C++-member spelling (plan-properties.md): the
    // getter/setter/deleter trio is emitted as the ordinary members
    // `__natpy_get_<name>` / `__natpy_set_<name>` / `__natpy_del_<name>`,
    // so the signature (which is what later stages key off) is renamed here.
    // `sig.name` is still the original property name at this point, so the
    // rename prefixes the property name directly.
    if (sig.property_kind != PropertyKind::None) {
        const char* prefix = "__natpy_get_";
        if (sig.property_kind == PropertyKind::Setter) {
            prefix = "__natpy_set_";
        } else if (sig.property_kind == PropertyKind::Deleter) {
            prefix = "__natpy_del_";
        }
        sig.name = prefix + sig.name;
    }
    for (const AstValue& deco_value : func_def.list("decorator_list")) {
        if (!deco_value.is_node()) continue;
        const AstNode& deco = deco_value.as_node();
        if (decorator_name_is(deco, "staticmethod")) {
            sig.is_static = true;
        } else if (decorator_name_is(deco, "classmethod")) {
            sig.is_classmethod = true;
            if (!sig.params.empty()) {
                for (const AstValue& v : func_def.list("body")) {
                    if (v.is_node() && subtree_uses_cls_value(v.as_node(), sig.params[0].name)) sig.uses_cls_value = true;
                }
            }
        } else if (decorator_name_is(deco, "overload")) {
            sig.is_overload = true;
            sig.has_own_body = overload_stub_has_own_body(func_def);
        } else if (decorator_name_is(deco, "abstractmethod")) {
            sig.is_abstract = true;
        } else if (decorator_name_is(deco, "final")) {
            sig.is_final = true;
        } else if (decorator_name_is(deco, "__inline__")) {
            sig.is_inline = true;
        } else if (decorator_name_is(deco, "__noexcept__")) {
            fold_noexcept_decorator(deco, sig);
        } else if (decorator_name_is(deco, "__opaque_body__")) {
            sig.is_opaque_body = true;
        } else {
            fold_lru_cache_decorator(deco, sig);
        }
    }
    return sig;
}

void extract_type_alias(const AstNode& stmt, std::vector<TypeAliasInfo>& out);

// Folds `@overload` stubs into the implementation that follows them
// (typing.overload): a stub is parked in `pending` under its name until the
// same-named undecorated definition arrives, which takes the parked stubs as
// its FunctionSig::overloads. Returns the signature to register, or nullopt
// for a stub. Stubs left with no implementation are reported by
// report_orphan_overloads.
std::optional<FunctionSig> fold_overload_stub(FunctionSig sig, std::map<std::string, std::vector<FunctionSig>>& pending) {
    if (sig.is_overload) {
        pending[sig.name].push_back(std::move(sig));
        return std::nullopt;
    }
    auto it = pending.find(sig.name);
    if (it != pending.end()) {
        sig.overloads = std::move(it->second);
        pending.erase(it);
    }
    return sig;
}

void report_orphan_overloads(const std::map<std::string, std::vector<FunctionSig>>& pending,
                             DiagnosticSink& diagnostics) {
    for (const auto& [name, stubs] : pending) {
        diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                 "'" + name + "' is declared with @overload but has no implementation: an "
                                 "undecorated definition must follow its @overload signatures",
                                 stubs.front().span);
    }
}

ClassDecl extract_class(const AstNode& class_def, const std::set<std::string>& module_fn_names,
                        const std::map<std::string, std::string>& module_bindings, DiagnosticSink& diagnostics) {
    ClassDecl decl;
    decl.name = class_def.string_field("name").value_or("");
    decl.span = class_def.span();
    decl.type_params = extract_type_params(class_def);

    for (const AstValue& base_value : class_def.list("bases")) {
        if (base_value.is_node()) {
            decl.bases.push_back(&base_value.as_node());
        }
    }

    for (const AstValue& deco_value : class_def.list("decorator_list")) {
        if (!deco_value.is_node()) continue;
        const AstNode& deco = deco_value.as_node();
        if (decorator_name_is(deco, "value_type")) {
            decl.is_value_type = true;
        } else if (decorator_name_is(deco, "dataclass")) {
            decl.dataclass = interpret_dataclass_decorator(deco, diagnostics);
        } else if (decorator_name_is(deco, "final")) {
            decl.is_final = true;
        } else if (decorator_name_is(deco, "runtime_checkable")) {
            decl.is_runtime_checkable = true;
        } else if (decorator_name_is(deco, "unique")) {
            decl.enum_unique = true;
        } else if (decorator_name_is(deco, "__cpp_include__")) {
            // A class may stack several `@__cpp_include__(...)` decorators
            // (one per header) -- each occurrence appends its own entry,
            // so a second/third stacked decorator does not clobber earlier
            // ones.
            if (std::optional<CppIncludeSpec> spec = interpret_cpp_include_decorator(deco); spec.has_value()) {
                decl.cpp_includes.push_back(std::move(*spec));
            }
        } else if (decorator_name_is(deco, "__instantiate__")) {
            const bool is_call = deco.kind() == "Call";
            if (!is_call || deco.list("args").empty() || !deco.list("keywords").empty()) {
                decl.instantiate_malformed = true;
            }
            for (const AstValue& a : deco.list("args")) {  // empty unless a Call
                const AstValue* val = a.is_node() && a.as_node().kind() == "Constant" ? a.as_node().get("value") : nullptr;
                if (val != nullptr && val->is_string() && !val->as_string().empty()) {
                    decl.instantiations.push_back(val->as_string());
                } else {
                    decl.instantiate_malformed = true;
                }
            }
        }
    }

    std::map<std::string, std::vector<FunctionSig>> pending_overloads;
    for (const AstValue& item_value : class_def.list("body")) {
        if (!item_value.is_node()) continue;
        const AstNode& item = item_value.as_node();
        if (item.kind() == "FunctionDef" || item.kind() == "AsyncFunctionDef") {
            std::optional<FunctionSig> sig =
                fold_overload_stub(extract_function_sig(item, module_fn_names, module_bindings), pending_overloads);
            if (sig.has_value()) decl.methods.push_back(std::move(*sig));
        } else if (item.kind() == "AnnAssign") {
            const AstNode* target = item.child("target");
            if (target == nullptr || target->kind() != "Name") {
                continue;  // an annotated shape S2 doesn't model (e.g. self.x: int)
            }
            Field field;
            field.name = get_id(*target);
            field.type = item.child("annotation");
            field.is_final = final_annotation_kind(field.type) != FinalAnnotation::None;
            field.default_expr = item.child("value");
            field.has_default = field.default_expr != nullptr;
            if (field.default_expr != nullptr && is_dataclass_field_call(*field.default_expr)) {
                interpret_dataclass_field_call(*field.default_expr, field);
            }
            field.span = item.span();
            decl.fields.push_back(std::move(field));
        } else if (item.kind() == "Expr") {
            // Class-body-level `__emit_cpp__("raw C++ text")` (docs/04-
            // compiler-internals/cpp-glue.md): a bare call expression
            // statement directly in the class body, same recognition shape
            // as the function-body form (checker.cpp's check_stmt), but
            // captured here at S2 time since class bodies are never walked
            // as a generic statement list at S5. Exactly one string-literal
            // positional argument; anything else is silently not captured
            // (S2 stays best-effort/lax by design).
            const AstNode* v = item.child("value");
            if (v != nullptr && v->kind() == "Call" && v->child("func") != nullptr &&
                v->child("func")->kind() == "Name" && get_id(*v->child("func")) == "__emit_cpp__") {
                const std::vector<AstValue>& args = v->list("args");
                if (args.size() == 1 && args[0].is_node() && args[0].as_node().kind() == "Constant") {
                    std::optional<std::string> text = args[0].as_node().string_field("value");
                    if (text.has_value()) decl.emit_cpp.push_back(*text);
                }
                if (!v->list("keywords").empty()) {
                    diagnostics.emplace_back(diagnostics::Severity::Error, diagnostics::Stage::Outline,
                                             "__emit_cpp__() in a class body declares C++ members: it takes the text alone",
                                             v->span());
                }
            }
        } else if (item.kind() == "Assign") {
            // `enum.Enum`/`IntEnum`/`StrEnum` member (value-vs-reference.md
            // §7): `NAME = <value>` directly in the class body. Captured
            // unconditionally (S2 doesn't resolve `bases`); S4 decides
            // whether this class is actually an enum and, if not, this
            // vector is simply left unused. A non-single/non-`Name` target
            // (`a = b = 1`, tuple-unpacking) is not an enum-member shape and
            // is skipped, matching this loop's general best-effort style.
            const std::vector<AstValue>& targets = item.list("targets");
            if (targets.size() == 1 && targets[0].is_node() && targets[0].as_node().kind() == "Name") {
                ClassDecl::EnumMember member;
                member.name = get_id(targets[0].as_node());
                member.value = item.child("value");
                member.span = item.span();
                decl.enum_members.push_back(std::move(member));
            }
        } else if (item.kind() == "TypeAlias") {
            // Class-body PEP-695 `type X = <value>` (ClassDecl::type_aliases'
            // own comment) -- same extraction as the module-level form,
            // just appended to this class's own vector instead of the
            // module outline's.
            extract_type_alias(item, decl.type_aliases);
        }
        // Everything else at class-body top level (Pass, a docstring Expr,
        // nested ClassDef, ...) is intentionally skipped: S2 only extracts
        // member *declarations*.
    }
    report_orphan_overloads(pending_overloads, diagnostics);

    // Group property methods (Phase B of the @property plan): every method
    // whose `property_kind` is set was renamed to `__natpy_get_<name>` /
    // `__natpy_set_<name>` / `__natpy_del_<name>` by extract_function_sig.
    // Strip that prefix to recover the property's original name, find-or-
    // create the matching PropertyDecl, and record which `methods` index
    // plays each role. The methods themselves stay in `methods` (codegen
    // emits them as ordinary C++ members); `properties` only adds the
    // grouping later stages need to synthesize the descriptor classes.
    for (size_t i = 0; i < decl.methods.size(); ++i) {
        const FunctionSig& m = decl.methods[i];
        if (m.property_kind == PropertyKind::None) continue;
        std::string prop_name;
        if (m.property_kind == PropertyKind::Getter && m.name.rfind("__natpy_get_", 0) == 0) {
            prop_name = m.name.substr(12);
        } else if (m.property_kind == PropertyKind::Setter && m.name.rfind("__natpy_set_", 0) == 0) {
            prop_name = m.name.substr(12);
        } else if (m.property_kind == PropertyKind::Deleter && m.name.rfind("__natpy_del_", 0) == 0) {
            prop_name = m.name.substr(12);
        } else {
            continue;  // best-effort: no recognizable prefix (shouldn't happen)
        }
        if (prop_name.empty()) continue;
        ClassDecl::PropertyDecl* pd = nullptr;
        for (ClassDecl::PropertyDecl& existing : decl.properties) {
            if (existing.name == prop_name) {
                pd = &existing;
                break;
            }
        }
        if (pd == nullptr) {
            ClassDecl::PropertyDecl fresh;
            fresh.name = prop_name;
            decl.properties.push_back(std::move(fresh));
            pd = &decl.properties.back();
        }
        if (m.property_kind == PropertyKind::Getter) {
            pd->getter_method = i;
        } else if (m.property_kind == PropertyKind::Setter) {
            pd->setter_method = i;
        } else {
            pd->deleter_method = i;
        }
    }

    // Best-effort interface-shape detection (classes-inheritance.md): no
    // fields and at least one @abstractmethod stub of its own. A class stays
    // shape-only (non-default-constructible) as long as it still declares an
    // abstract requirement, even if it also carries concrete mixin bodies --
    // CPython's `collections.abc.Sequence` is exactly this shape (`index`/
    // `count` are concrete, `__getitem__` stays abstract; `Sequence()` still
    // raises `TypeError`). S4 does the real validation; this is only a hint.
    decl.is_interface_shape = false;
    if (decl.fields.empty()) {
        for (const FunctionSig& m : decl.methods) {
            if (m.is_abstract) {
                decl.is_interface_shape = true;
                break;
            }
        }
    }

    return decl;
}

// Modules that are never real NatPy project modules to `#include`: they are
// either a CPython-only no-op (`__future__`) or a name the compiler
// recognizes directly by its literal decorator/base-class spelling rather
// than by resolving an import (`dataclass`/`value_type` from `dataclasses`/
// `natpy`, `ABC`/`abstractmethod` from `abc`, `Callable` etc. from
// `typing`, `Enum`/`IntEnum`/`StrEnum` from `enum`). The `natpy` package
// here is the CPython compatibility shim
// (runtime/python/natpy/__init__.py) that lets fixtures run under CPython
// too (testing.md §4.1) -- it has no C++ counterpart to `#include`. Treating
// all of these as recognized no-ops (no ImportDecl, no graph edge) mirrors
// `__future__`'s existing handling; this is an S2 concern (which imports
// form real project graph edges), not an S4 name-resolution concern. Unlike
// `ABC`/`Protocol`, `Enum`/`IntEnum`/`StrEnum` still have real codegen
// consequences downstream (value-vs-reference.md §7) -- S4 recognizes their
// bare, module-empty spelling the same way it recognizes the seven builtin
// exception names (sema/types.cpp's is_enum_base_name), it just never needs
// an ImportDecl/graph edge to do so.
bool is_recognized_external_module(const std::string& module) {
    // `types` is on this whitelist: its symbols this compiler recognizes at
    // all (`NoneType`) are structural markers resolved by literal name
    // (sema/types.cpp's resolve_name), not real compiled content --
    // `types.py` has no NatPy-native runtime object to back a
    // `ModuleType`/`FunctionType`/etc. import against (05-stdlib/
    // scope-triage.md's "no VM/no introspection" rubric, same reasoning as
    // `sys`/`os`). `copy` joins for the same reason `dataclasses` does:
    // `deepcopy` is a leaf compiler intrinsic recognized purely by its bare
    // call-site name (sema/checker.cpp's type_of_call, docs/05-stdlib/
    // modules.md's `copy` row) -- `from copy import deepcopy` has nothing
    // real to resolve.
    //
    // `typing`, `abc` and `collections` are NOT here: all three are real
    // compiled stdlib modules now. `typing` re-exports the real collection
    // ABCs (from `collections.abc`, which re-exports them from `builtins.py`
    // under `_`-prefixed names), declares real `ContextManager`/`Supports*`
    // interfaces, and declares the compile-time markers as placeholder
    // classes so `from typing import <name>` resolves; `abc` declares a real
    // `class ABC`; `collections` re-exports `OrderedDict` (from `builtins`'s
    // `_OrderedDict`). The marker *semantics* still come from
    // `sema/types.cpp`'s bare-name special cases, which run before import
    // resolution.
    return module == "__future__" || module == "dataclasses" ||
           module == "natpy" || module == "types" ||
           module == "enum" || module == "copy" ||
           module == "cython" || module == "cython.libcpp" || module == "cython.libc.stdint";
}

// The real exports of the `natpy` CPython-compatibility shim (docs/04-compiler-internals/cpp-glue.md's
// mandatory-import contract): the dunder-spelled compiler primitives, `value_type` and the `likely`/`unlikely`
// branch hints. Anything else imported `from natpy` is not a real natpy export.
bool is_natpy_glue_symbol(const std::string& name) {
    return name == "value_type" || name == "__cpp_include__" || name == "__emit_cpp__" ||
           name == "__inline__" || name == "__noexcept__" || name == "__opaque_body__" || name == "__instantiate__" ||
           name == "likely" || name == "unlikely";
}

void extract_import(const AstNode& import_node, ModuleOutline& outline, std::vector<ImportDecl>& out) {
    for (const AstValue& alias_value : import_node.list("names")) {
        if (!alias_value.is_node()) continue;
        const AstNode& alias = alias_value.as_node();
        std::string module = alias.string_field("name").value_or("");
        if (module == "natpy") {
            // `import natpy` / `import natpy as X` -- records the local
            // module-bound name so `natpy.__emit_cpp__(...)` module-
            // qualified usage can be recognized (cpp-glue.md).
            outline.natpy_module_import = alias.string_field("asname").value_or(std::string("natpy"));
        }
        if (is_recognized_external_module(module)) continue;  // see is_recognized_external_module
        ImportDecl decl;
        decl.kind = ImportKind::Import;
        decl.module = module;
        decl.module_alias = alias.string_field("asname");
        decl.span = import_node.span();
        out.push_back(std::move(decl));
    }
}

void extract_import_from(const AstNode& import_from_node, ModuleOutline& outline, std::vector<ImportDecl>& out,
                          DiagnosticSink& diagnostics) {
    std::string module = import_from_node.string_field("module").value_or("");

    if (module == "natpy") {
        // `from natpy import __emit_cpp__, __cpp_include__, ...`: records
        // the local (post-`as`) bound name -> canonical primitive name, so
        // later use sites (S2's own decorator/class-body-emit_cpp
        // recognition below, and S6's sema/checker.cpp body checker) can
        // enforce the mandatory-import rule (cpp-glue.md). `natpy` itself
        // carries no compiled content (is_recognized_external_module), so
        // this never becomes a real ImportDecl/graph edge.
        for (const AstValue& alias_value : import_from_node.list("names")) {
            if (!alias_value.is_node()) continue;
            const AstNode& alias = alias_value.as_node();
            std::string name = alias.string_field("name").value_or("");
            std::string local_name = alias.string_field("asname").value_or(name);
            if (!is_natpy_glue_symbol(name)) {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Outline,
                    "'" + name +
                        "' is not a recognized natpy export -- natpy only exports 'value_type', "
                        "'__cpp_include__', '__emit_cpp__', '__inline__', '__noexcept__', '__opaque_body__', "
                        "'__instantiate__', 'likely' and 'unlikely' "
                        "(docs/04-compiler-internals/cpp-glue.md)",
                    alias.span());
                continue;
            }
            outline.natpy_symbol_imports[local_name] = name;
        }
    }

    // See is_recognized_external_module: `__future__`, `dataclasses`,
    // `typing`, `abc`, and `natpy` (the CPython compatibility shim) never
    // enter the outline -- they carry no NatPy semantics of their own (the
    // symbols they import, e.g. `dataclass`/`value_type`/`ABC`, are
    // recognized directly by literal name elsewhere in this file) and have
    // no #include/graph-edge counterpart.
    if (is_recognized_external_module(module)) return;

    ImportDecl decl;
    decl.kind = ImportKind::FromImport;
    decl.module = module;
    decl.level = static_cast<int>(import_from_node.int_field("level").value_or(0));
    decl.span = import_from_node.span();
    for (const AstValue& alias_value : import_from_node.list("names")) {
        if (!alias_value.is_node()) continue;
        const AstNode& alias = alias_value.as_node();
        ImportedSymbol sym;
        sym.name = alias.string_field("name").value_or("");
        sym.alias = alias.string_field("asname");
        sym.span = alias.span();
        decl.symbols.push_back(std::move(sym));
    }
    out.push_back(std::move(decl));
}

void extract_type_alias(const AstNode& stmt, std::vector<TypeAliasInfo>& out) {
    TypeAliasInfo info;
    const AstNode* name_node = stmt.child("name");
    if (name_node == nullptr || name_node->kind() != "Name") return;
    info.name = get_id(*name_node);
    info.value = stmt.child("value");
    info.span = stmt.span();
    info.type_params = extract_type_params(stmt);
    out.push_back(std::move(info));
}

// A direct int/bool literal: `Constant` int/bool, or `-<int>` (CPython parses a negative literal
// as UnaryOp(USub, Constant)).
std::optional<LiteralConst> int_or_bool_literal(const AstNode* node) {
    if (node == nullptr) return std::nullopt;
    if (node->kind() == "Constant") {
        if (std::optional<bool> b = node->bool_field("value")) return LiteralConst{*b ? 1 : 0, true};
        if (std::optional<int64_t> i = node->int_field("value")) return LiteralConst{*i, false};
        return std::nullopt;
    }
    if (node->kind() == "UnaryOp") {
        const AstNode* op = node->child("op");
        const AstNode* operand = node->child("operand");
        if (op == nullptr || op->kind() != "USub" || operand == nullptr || operand->kind() != "Constant") {
            return std::nullopt;
        }
        if (operand->bool_field("value").has_value()) return std::nullopt;
        if (std::optional<int64_t> i = operand->int_field("value")) return LiteralConst{-*i, false};
    }
    return std::nullopt;
}

// modules.md §9: only `Final` / `Final[int]` / `Final[bool]` bound to a direct int/bool literal
// is a constant a conditional import may read. `Final[bool]` takes only a bool literal.
std::optional<LiteralConst> literal_final_value(TypeExpr annotation, const AstNode* value) {
    FinalAnnotation kind = final_annotation_kind(annotation);
    if (kind == FinalAnnotation::None) return std::nullopt;
    std::optional<LiteralConst> lit = int_or_bool_literal(value);
    if (!lit.has_value() || kind == FinalAnnotation::Bare) return lit;
    const AstNode* slice = annotation->child("slice");
    std::string inner = slice != nullptr && slice->kind() == "Name" ? get_id(*slice) : "";
    if (inner == "int") return lit;
    if (inner == "bool" && lit->is_bool) return lit;
    return std::nullopt;
}

void maybe_extract_module_var(const AstNode& stmt, std::vector<ModuleVar>& out) {
    if (stmt.kind() != "AnnAssign") return;
    const AstNode* target = stmt.child("target");
    if (target == nullptr || target->kind() != "Name") return;
    ModuleVar var;
    var.name = get_id(*target);
    var.type = stmt.child("annotation");
    var.value = stmt.child("value");
    var.literal_final_value = literal_final_value(var.type, var.value);
    var.span = stmt.span();
    out.push_back(std::move(var));
}

// A conditional-import condition (modules.md §9): int/bool literals, imported constant names
// (`X` or `mod.X`), comparisons, `and`/`or`/`not`. Names are resolved and the value computed by
// S2.6 (graph/conditional_imports.cpp); S2 only checks the shape.
void validate_import_condition(const AstNode& node, DiagnosticSink& diagnostics) {
    const std::string& kind = node.kind();
    bool ok = false;
    if (kind == "Constant" || kind == "UnaryOp") {
        ok = int_or_bool_literal(&node).has_value();
        if (!ok && kind == "UnaryOp") {
            const AstNode* op = node.child("op");
            const AstNode* operand = node.child("operand");
            if (op != nullptr && op->kind() == "Not" && operand != nullptr) {
                validate_import_condition(*operand, diagnostics);
                return;
            }
        }
    } else if (kind == "Name") {
        ok = true;
    } else if (kind == "Attribute") {
        const AstNode* base = node.child("value");
        while (base != nullptr && base->kind() == "Attribute") base = base->child("value");
        ok = base != nullptr && base->kind() == "Name";
    } else if (kind == "BoolOp") {
        for (const AstValue& v : node.list("values")) {
            if (v.is_node()) validate_import_condition(v.as_node(), diagnostics);
        }
        return;
    } else if (kind == "Compare") {
        ok = true;
        for (const AstValue& op : node.list("ops")) {
            const std::string& op_kind = op.is_node() ? op.as_node().kind() : std::string();
            if (op_kind != "Eq" && op_kind != "NotEq" && op_kind != "Lt" && op_kind != "LtE" && op_kind != "Gt" &&
                op_kind != "GtE") {
                ok = false;
            }
        }
        if (ok) {
            if (const AstNode* left = node.child("left")) validate_import_condition(*left, diagnostics);
            for (const AstValue& v : node.list("comparators")) {
                if (v.is_node()) validate_import_condition(v.as_node(), diagnostics);
            }
            return;
        }
    }
    if (!ok) {
        diagnostics.emplace_back(
            Severity::Error, Stage::Outline,
            "unsupported expression in a conditional import condition: only int/bool literals, imported "
            "Final constants, comparisons (==, !=, <, <=, >, >=), 'and', 'or' and 'not' are allowed",
            node.span());
    }
}

// A module-level `if` is a conditional-import block (modules.md §9): every arm holds only
// imports or nested conditional-import blocks. S2.6 later splices the selected arm into the body.
void validate_conditional_import_block(const AstNode& if_node, DiagnosticSink& diagnostics) {
    if (const AstNode* test = if_node.child("test")) validate_import_condition(*test, diagnostics);
    for (const char* field : {"body", "orelse"}) {
        for (const AstValue& v : if_node.list(field)) {
            if (!v.is_node()) continue;
            const AstNode& stmt = v.as_node();
            if (stmt.kind() == "If") {
                validate_conditional_import_block(stmt, diagnostics);
            } else if (stmt.kind() == "Import" || stmt.kind() == "ImportFrom") {
                // The cpp-glue mandatory-import check runs in S2, before an arm is selected.
                bool imports_natpy = stmt.string_field("module").value_or("") == "natpy";
                for (const AstValue& a : stmt.list("names")) {
                    imports_natpy = imports_natpy || (stmt.kind() == "Import" && a.is_node() &&
                                                      a.as_node().string_field("name").value_or("") == "natpy");
                }
                if (imports_natpy) {
                    diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                              "'natpy' cannot be imported inside a conditional import block",
                                              stmt.span());
                }
            } else {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Outline,
                    "statement of kind '" + stmt.kind() +
                        "' is not allowed in a module-level conditional import block; only imports and "
                        "nested conditional import blocks are permitted",
                    stmt.span());
            }
        }
    }
}

struct ConditionalArms {
    bool any_import = false;
    bool any_other = false;
};

void scan_conditional_arms(const AstNode& if_node, ConditionalArms& arms) {
    for (const char* field : {"body", "orelse"}) {
        for (const AstValue& v : if_node.list(field)) {
            if (!v.is_node()) continue;
            const std::string& kind = v.as_node().kind();
            if (kind == "If") {
                scan_conditional_arms(v.as_node(), arms);
            } else {
                (kind == "Import" || kind == "ImportFrom" ? arms.any_import : arms.any_other) = true;
            }
        }
    }
}

// A module-level `if` that selects no import is a program's code, not a conditional import: `if __name__ == ...:`.
void report_module_level_if(const AstNode& if_node, DiagnosticSink& diagnostics) {
    const AstNode* test = if_node.child("test");
    const AstNode* left = test != nullptr && test->kind() == "Compare" ? test->child("left") : nullptr;
    const bool main_guard = left != nullptr && left->kind() == "Name" && get_id(*left) == "__name__";
    diagnostics.emplace_back(
        Severity::Error, Stage::Outline,
        main_guard ? "'if __name__ == ...' is not allowed at module top level, which only declares: the program starts "
                     "in 'def __main__() -> int' of the entry module (modules.md §6)"
                   : "'if' is not allowed at module top level, which only declares: it may only select imports "
                     "(modules.md §9) -- run code from a function, the program's being 'def __main__() -> int' "
                     "(modules.md §6)",
        if_node.span());
}

// Module top level is declarations-only (modules.md's normative rule): a
// module's public surface is exactly its imports/classes/functions/
// variables/type-aliases, nothing else runs merely by importing it. Only
// Import/ImportFrom and conditional-import `if` blocks (which must precede
// every other top-level statement -- no late/lazy imports), ClassDef,
// FunctionDef/AsyncFunctionDef, AnnAssign (the only spelling of a
// module-level variable declaration -- a bare, unannotated `x = v` is not
// one), and TypeAlias are permitted, plus a
// single leading bare string-literal Expr (a module docstring), which is
// allowed but produces nothing at all -- no ModuleVar, no diagnostic, no
// downstream node (checker.cpp's walk_block_stmts mirrors this same skip
// so S5 never re-examines it either). Anything else is a Stage::Outline
// error.
void require_natpy_symbol(const ModuleOutline& outline, const std::string& name,
                          const natpy::diagnostics::SourceSpan& span, DiagnosticSink& diagnostics);

void walk_module_body(const AstNode& module_node, ModuleOutline& outline, DiagnosticSink& diagnostics,
                      const std::set<std::string>& module_fn_names,
                      const std::map<std::string, std::string>& module_bindings) {
    bool seen_non_import = false;
    bool seen_first_stmt = false;
    std::map<std::string, std::vector<FunctionSig>> pending_overloads;
    for (const AstValue& stmt_value : module_node.list("body")) {
        if (!stmt_value.is_node()) continue;
        const AstNode& stmt = stmt_value.as_node();
        const std::string& kind = stmt.kind();
        bool is_first = !seen_first_stmt;
        seen_first_stmt = true;

        if (is_first && kind == "Expr") {
            const AstNode* value = stmt.child("value");
            if (value != nullptr && constant_string(*value).has_value()) {
                continue;
            }
        }

        if (kind == "Import" || kind == "ImportFrom") {
            if (seen_non_import) {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Outline,
                    "late import: imports must precede every other module-level statement -- "
                    "no late or lazy imports",
                    stmt.span());
                continue;
            }
            if (kind == "Import") {
                extract_import(stmt, outline, outline.imports);
            } else {
                extract_import_from(stmt, outline, outline.imports, diagnostics);
            }
            continue;
        }
        if (kind == "If") {
            ConditionalArms arms;
            scan_conditional_arms(stmt, arms);
            if (!arms.any_import) {
                report_module_level_if(stmt, diagnostics);
                continue;
            }
            if (seen_non_import && !arms.any_other) {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Outline,
                    "late import: a conditional import block must precede every other module-level "
                    "statement except imports",
                    stmt.span());
                continue;
            }
            validate_conditional_import_block(stmt, diagnostics);
            continue;
        }
        if (kind == "Expr" && is_module_cpp_include_stmt(stmt)) {
            const AstNode& call = *stmt.child("value");
            std::optional<CppIncludeSpec> spec = interpret_cpp_include_decorator(call);
            if (!spec.has_value() || call.list("args").size() != 1) {
                diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                         "__cpp_include__() takes one string-literal header name, plus the optional "
                                         "'undef_capture' and 'cpp_only' keywords (docs/04-compiler-internals/"
                                         "cpp-glue.md)",
                                         stmt.span());
            } else {
                require_natpy_symbol(outline, "__cpp_include__", stmt.span(), diagnostics);
                outline.cpp_includes.push_back(std::move(*spec));
            }
            continue;
        }
        seen_non_import = true;

        if (kind == "ClassDef") {
            outline.classes.push_back(extract_class(stmt, module_fn_names, module_bindings, diagnostics));
        } else if (kind == "FunctionDef" || kind == "AsyncFunctionDef") {
            std::optional<FunctionSig> sig =
                fold_overload_stub(extract_function_sig(stmt, module_fn_names, module_bindings), pending_overloads);
            if (sig.has_value()) {
                std::string fn_name = sig->name;  // capture before the move below
                outline.functions.push_back(std::move(*sig));
                // Every module-level function is a *candidate* custom-
                // decorator template (function-decorators.md §3); S4/S5 own
                // the shape validation that decides whether it actually is
                // one (and then it stops being emitted as a normal function).
                DecoratorTemplate tpl;
                tpl.name = std::move(fn_name);
                tpl.def = &stmt;
                tpl.span = stmt.span();
                outline.decorators.push_back(std::move(tpl));
            }
        } else if (kind == "TypeAlias") {
            extract_type_alias(stmt, outline.type_aliases);
        } else if (kind == "AnnAssign") {
            maybe_extract_module_var(stmt, outline.variables);
        } else if (kind == "Assign") {
            // `__all__` only lists what `import *`, which NatPy has not, would take.
            const std::vector<AstValue>& targets = stmt.list("targets");
            if (targets.size() == 1 && targets[0].is_node() && targets[0].as_node().string_field("id") == "__all__") continue;
            diagnostics.emplace_back(
                Severity::Error, Stage::Outline,
                "module-level variable must have a type annotation (`name: Type = ...`); "
                "bare assignment is not allowed at module top level (a type alias is `type name = ...`)",
                stmt.span());
        } else {
            diagnostics.emplace_back(
                Severity::Error, Stage::Outline,
                "statement of kind '" + kind +
                    "' is not allowed at module top level; only imports, class/function "
                    "declarations, annotated variable declarations, and type aliases are permitted",
                stmt.span());
        }
    }
    report_orphan_overloads(pending_overloads, diagnostics);
}

// ---- mandatory-import enforcement for the natpy cpp-glue primitives ----

bool natpy_symbol_imported(const ModuleOutline& outline, const std::string& name) {
    return outline.natpy_symbol_imports.count(name) != 0;
}

void require_natpy_symbol(const ModuleOutline& outline, const std::string& name,
                           const natpy::diagnostics::SourceSpan& span, DiagnosticSink& diagnostics) {
    if (natpy_symbol_imported(outline, name)) return;
    diagnostics.emplace_back(Severity::Error, Stage::Outline, missing_natpy_import_message(name), span);
}

void validate_function_natpy_glue_usage(const FunctionSig& fn, DiagnosticSink& diagnostics) {
    if (fn.noexcept_malformed) {
        diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                 "@__noexcept__ takes no argument or one literal bool (True or False)", fn.span);
    }
}

// Walks the already-extracted outline checking the arguments of the natpy cpp-glue decorators, and that a class-body
// `__emit_cpp__` is backed by a real `from natpy import __emit_cpp__` in this same file (cpp-glue.md's
// mandatory-import rule; canonical_markers.cpp checks the decorators' imports). Method-body
// `__emit_cpp__` usage is a separate, S5/S6 concern -- see sema/checker.cpp
// (BodyChecker never sees class-body/decorator forms, since class bodies
// and decorator lists are not walked as generic statement lists).
void validate_natpy_glue_imports(const ModuleOutline& outline, DiagnosticSink& diagnostics) {
    for (const ClassDecl& cls : outline.classes) {
        if (!cls.emit_cpp.empty()) {
            require_natpy_symbol(outline, "__emit_cpp__", cls.span, diagnostics);
        }
        if (cls.instantiate_malformed) {
            diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                     "@__instantiate__ takes one or more non-empty string literals, each a C++ "
                                     "template-argument list",
                                     cls.span);
        } else if (!cls.instantiations.empty() && cls.type_params.empty()) {
            diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                     "@__instantiate__ applies to a generic class only; '" + cls.name + "' has no type parameters",
                                     cls.span);
        }
        for (const FunctionSig& method : cls.methods) {
            validate_function_natpy_glue_usage(method, diagnostics);
        }
    }
    for (const FunctionSig& fn : outline.functions) {
        validate_function_natpy_glue_usage(fn, diagnostics);
    }
}

// ---- FP_out: canonical serialization + hash -----------------------------

// Every field of `node`'s subtree, spans excluded. An expression whose *type* S4 infers (a bare
// `Final` initializer, modules.md §8) feeds FP_out through this exact dump, so any edit that could
// change the inferred type changes the fingerprint.
std::string canonical_ast_dump(const AstNode* node);
std::string canonical_ast_value_dump(const AstValue& v) {
    if (v.is_null()) return "~";
    if (v.is_bool()) return v.as_bool() ? "T" : "F";
    if (v.is_int()) return "i" + std::to_string(v.as_int());
    if (v.is_double()) return "f" + std::to_string(v.as_double());
    if (v.is_string()) return "s" + std::to_string(v.as_string().size()) + ":" + v.as_string();
    if (v.is_bytes()) return "b" + std::to_string(v.as_bytes().size()) + ":" + v.as_bytes();
    if (v.is_node()) return canonical_ast_dump(&v.as_node());
    std::string out = "[";
    for (const AstValue& e : v.as_list()) out += canonical_ast_value_dump(e) + ",";
    return out + "]";
}
std::string canonical_ast_dump(const AstNode* node) {
    if (node == nullptr) return "-";
    std::string out = node->kind() + "(";
    for (const auto& [name, value] : node->fields()) out += name + "=" + canonical_ast_value_dump(value) + ";";
    return out + ")";
}

std::string canonical_expr_shape(const AstNode* node) {
    if (node == nullptr) return "-";
    const std::string& kind = node->kind();
    if (kind == "Name") {
        return "N:" + get_id(*node);
    }
    if (kind == "Attribute") {
        return "A:" + canonical_expr_shape(node->child("value")) + "." + node->string_field("attr").value_or("");
    }
    if (kind == "Subscript") {
        return "S:" + canonical_expr_shape(node->child("value")) + "[" +
               canonical_expr_shape(node->child("slice")) + "]";
    }
    if (kind == "Tuple" || kind == "List") {
        std::string out = (kind == "Tuple") ? "T(" : "L(";
        bool first = true;
        for (const AstValue& elt : node->list("elts")) {
            if (!first) out += ",";
            first = false;
            out += elt.is_node() ? canonical_expr_shape(&elt.as_node()) : "-";
        }
        out += ")";
        return out;
    }
    if (kind == "BinOp") {
        const AstNode* op = node->child("op");
        return "B:" + canonical_expr_shape(node->child("left")) + (op != nullptr ? op->kind() : "?") +
               canonical_expr_shape(node->child("right"));
    }
    if (kind == "UnaryOp") {
        const AstNode* op = node->child("op");
        return "U:" + std::string(op != nullptr ? op->kind() : "?") + canonical_expr_shape(node->child("operand"));
    }
    if (kind == "Constant") {
        const AstValue* value = node->get("value");
        if (value == nullptr || value->is_null()) return "C:None";
        if (value->is_bool()) return value->as_bool() ? "C:True" : "C:False";
        if (value->is_int()) return "C:i" + std::to_string(value->as_int());
        if (value->is_double()) return "C:f" + std::to_string(value->as_double());
        if (value->is_string()) return "C:s" + value->as_string();
        return "C:?";
    }
    if (kind == "Call") {
        std::string out = "Call(" + canonical_expr_shape(node->child("func"));
        for (const AstValue& a : node->list("args")) {
            out += ",";
            out += a.is_node() ? canonical_expr_shape(&a.as_node()) : "-";
        }
        out += ")";
        return out;
    }
    // Fallback: at least the node kind, so the fingerprint still changes
    // when an unrecognized expression shape is swapped for a different one.
    // Not a perfect canonicalization -- pipeline.md only requires FP_out to
    // be deterministic, not exhaustively precise.
    return "?" + kind;
}

// Canonical shape of a statement subtree -- statement kinds recursively,
// with names/params/returns for nested `def`s. Used only for the decorator-
// template fingerprint (below): the wrapper template is *generated from the
// decorator definition's body*, so that body must feed FP_out or a wrapper
// edit would not invalidate the outline (same-module-only today, but this is
// exactly the property cross-module decorators will depend on). This is a
// bounded second exception to "S2 never enters a function body" (the other
// being generator detection), justified the same way: a decorator's body is
// not an ordinary callable body, it *is* the codegen input for §5.
std::string canonical_stmt_shape(const AstNode* node) {
    if (node == nullptr) return "-";
    const std::string& kind = node->kind();
    if (kind == "FunctionDef" || kind == "AsyncFunctionDef") {
        std::string out = (kind == "FunctionDef" ? "def:" : "async def:") + node->string_field("name").value_or("") + "(";
        const AstNode* args = node->child("args");
        if (args != nullptr) {
            auto append_params = [&](const char* field) {
                for (const AstValue& pv : args->list(field)) {
                    if (!pv.is_node()) continue;
                    const AstNode& p = pv.as_node();
                    out += p.string_field("arg").value_or("") + ":";
                    out += canonical_expr_shape(p.child("annotation")) + ",";
                }
            };
            append_params("posonlyargs");
            append_params("args");
            append_params("kwonlyargs");
            if (const AstNode* vararg = args->child("vararg")) {
                out += "*" + vararg->string_field("arg").value_or("") + ":";
                out += canonical_expr_shape(vararg->child("annotation")) + ",";
            }
            if (const AstNode* kwarg = args->child("kwarg")) {
                out += "**" + kwarg->string_field("arg").value_or("") + ":";
                out += canonical_expr_shape(kwarg->child("annotation")) + ",";
            }
        }
        out += ")->" + canonical_expr_shape(node->child("returns")) + "{";
        for (const AstValue& s : node->list("body")) {
            out += s.is_node() ? canonical_stmt_shape(&s.as_node()) : "-";
        }
        out += "}";
        return out;
    }
    std::string out = kind + "(";
    // Read a bounded set of statement-bearing fields so nested bodies and
    // call/value shapes participate, without serializing the entire AST.
    if (const AstNode* value = node->child("value")) out += canonical_expr_shape(value);
    if (const AstNode* call = node->child("func")) out += canonical_expr_shape(call);
    if (const AstNode* test = node->child("test")) out += canonical_expr_shape(test);
    for (const char* body_field : {"body", "orelse", "handlers"}) {
        for (const AstValue& s : node->list(body_field)) {
            if (s.is_node()) out += canonical_stmt_shape(&s.as_node());
        }
    }
    out += ")";
    return out;
}

// Canonical shape of a custom-decorator template definition: its signature
// plus the *whole* definition body (via canonical_stmt_shape) -- the input
// the wrapper-template codegen consumes.
std::string canonical_decorator_template_shape(const DecoratorTemplate& tpl) {
    std::string out = "decorator:" + tpl.name + ":";
    if (tpl.def != nullptr) out += canonical_stmt_shape(tpl.def);
    return out;
}

void append_param(std::ostringstream& out, const Param& p) {
    out << static_cast<int>(p.kind) << ":" << p.name << ":" << canonical_expr_shape(p.type) << ":"
        << (p.has_default ? canonical_expr_shape(p.default_expr) : std::string("-")) << ",";
}

std::string join_type_params(const std::vector<TypeParamInfo>& type_params) {
    std::string out;
    for (size_t i = 0; i < type_params.size(); ++i) {
        if (i != 0) out += ",";
        out += type_params[i].name + ":bound=" + canonical_expr_shape(type_params[i].bound) + ":constraints=(";
        for (const TypeExpr& c : type_params[i].constraints) out += canonical_expr_shape(c) + ",";
        out += "):default=" + canonical_expr_shape(type_params[i].default_value);
    }
    return out;
}

void append_function(std::ostringstream& out, const FunctionSig& fn) {
    out << "fn:" << fn.name << "(";
    for (const Param& p : fn.params) append_param(out, p);
    out << ")->" << canonical_expr_shape(fn.return_type) << ":static=" << fn.is_static
        << ":cls=" << fn.is_classmethod << ":ovl=" << fn.is_overload << ":own=" << fn.has_own_body
        << ":abs=" << fn.is_abstract
        << ":inline=" << fn.is_inline << ":noexcept=" << static_cast<int>(fn.noexcept_spec)
        << ":tparams=" << join_type_params(fn.type_params) << ":decorators(";
    for (const DecoratorApplication& app : fn.decorator_apps) {
        out << app.name << "(";
        if (app.module.has_value()) out << "module=" << *app.module << ";";
        for (const DecoratorArg& a : app.args) {
            out << a.name.value_or("-") << "=" << canonical_expr_shape(a.value) << ",";
        }
        out << ");";
    }
    out << "):overloads(";
    for (const FunctionSig& stub : fn.overloads) append_function(out, stub);
    out << ");";
}

std::string canonical_outline_string(const ModuleOutline& outline) {
    std::ostringstream out;
    out << "module:" << outline.dotted_name << "\n";

    out << "imports[\n";
    for (const ImportDecl& imp : outline.imports) {
        out << (imp.kind == ImportKind::Import ? "import:" : "from:") << imp.module << ":level=" << imp.level
            << ":alias=" << imp.module_alias.value_or("-") << ":syms(";
        for (const ImportedSymbol& sym : imp.symbols) {
            out << sym.name << "=" << sym.alias.value_or("-") << ",";
        }
        out << ")\n";
    }
    for (const AstValue& v : outline.ast.list("body")) {
        if (v.is_node() && v.as_node().kind() == "If") out << "conditional:" << canonical_ast_dump(&v.as_node()) << "\n";
    }
    out << "]\n";

    out << "classes[\n";
    out << "cpp_includes:";
    for (const CppIncludeSpec& spec : outline.cpp_includes) {
        out << "[" << spec.header << ":cpp_only=" << spec.cpp_only << ":";
        for (const CppIncludeCapture& cap : spec.undef_capture) {
            out << cap.symbol << "=" << cap.cpp_type.value_or("-") << ",";
        }
        out << "]";
    }
    out << "\n";
    for (const ClassDecl& cls : outline.classes) {
        out << "class:" << cls.name << ":bases(";
        for (TypeExpr base : cls.bases) out << canonical_expr_shape(base) << ",";
        out << "):value_type=" << cls.is_value_type << ":dataclass=" << cls.dataclass.present << ","
            << cls.dataclass.frozen << "," << cls.dataclass.eq << "," << cls.dataclass.order << ","
            << cls.dataclass.unsafe_hash << "," << cls.dataclass.init << "," << cls.dataclass.repr << ":iface=" << cls.is_interface_shape
            << ":cpp_includes=";
        for (const CppIncludeSpec& spec : cls.cpp_includes) {
            out << "[" << spec.header << ":cpp_only=" << spec.cpp_only << ":";
            for (const CppIncludeCapture& cap : spec.undef_capture) {
                out << cap.symbol << "=" << cap.cpp_type.value_or("-") << ",";
            }
            out << "]";
        }
        out << ":tparams=" << join_type_params(cls.type_params) << "\n";
        for (const Field& f : cls.fields) {
            out << "  field:" << f.name << ":" << canonical_expr_shape(f.type) << ":compare=" << f.compare << ":repr=" << f.repr
                << ":init=" << f.init
                << ":hash=" << (f.hash.has_value() ? (*f.hash ? "1" : "0") : "-")
                << ":factory=" << canonical_expr_shape(f.default_factory);
            if (final_annotation_kind(f.type) == FinalAnnotation::Bare) out << ":init=" << canonical_ast_dump(f.default_expr);
            out << ";\n";
        }
        for (const std::string& raw : cls.emit_cpp) {
            out << "  emit_cpp:" << raw << ";\n";
        }
        for (const ClassDecl::EnumMember& em : cls.enum_members) {
            out << "  enum_member:" << em.name << ":" << canonical_expr_shape(em.value) << ";\n";
        }
        for (const FunctionSig& m : cls.methods) {
            out << "  ";
            append_function(out, m);
            out << "\n";
        }
    }
    out << "]\n";

    out << "functions[\n";
    for (const FunctionSig& fn : outline.functions) {
        append_function(out, fn);
        out << "\n";
    }
    out << "]\n";

    out << "decorators[\n";
    for (const DecoratorTemplate& d : outline.decorators) {
        out << canonical_decorator_template_shape(d) << "\n";
    }
    out << "]\n";

    out << "type_aliases[\n";
    for (const TypeAliasInfo& alias : outline.type_aliases) {
        out << "alias:" << alias.name << ":" << canonical_expr_shape(alias.value)
            << ":tparams=" << join_type_params(alias.type_params) << "\n";
    }
    out << "]\n";

    out << "variables[\n";
    for (const ModuleVar& v : outline.variables) {
        out << "var:" << v.name << ":" << canonical_expr_shape(v.type);
        if (final_annotation_kind(v.type) == FinalAnnotation::Bare) out << ":init=" << canonical_ast_dump(v.value);
        if (v.literal_final_value.has_value()) out << ":const=" << v.literal_final_value->value;
        out << "\n";
    }
    out << "]\n";

    return out.str();
}

// Deterministic 64-bit FNV-1a hash. Mirrors discovery/module_map.h's
// fnv1a_hash (see pipeline.md §3's SrcHash) but kept local: outline
// extraction has no other reason to depend on the discovery module, and this
// is a handful of lines.
uint64_t fnv1a_hash_local(const std::string& bytes) {
    constexpr uint64_t offset_basis = 14695981039346656037ULL;
    constexpr uint64_t prime = 1099511628211ULL;
    uint64_t hash = offset_basis;
    for (unsigned char byte : bytes) {
        hash ^= byte;
        hash *= prime;
    }
    return hash;
}

}  // namespace

bool overload_stub_has_own_body(const AstNode& func_def) {
    for (const AstValue& v : func_def.list("body")) {
        if (!v.is_node()) continue;
        const AstNode& stmt = v.as_node();
        if (stmt.kind() == "Pass") continue;
        if (stmt.kind() == "Expr") {
            const AstNode* value = stmt.child("value");
            const AstValue* c = value != nullptr && value->kind() == "Constant" ? value->get("value") : nullptr;
            if (c != nullptr && c->is_string()) continue;
        }
        return true;
    }
    return false;
}

bool is_module_cpp_include_stmt(const AstNode& stmt) {
    if (stmt.kind() != "Expr") return false;
    const AstNode* value = stmt.child("value");
    if (value == nullptr || value->kind() != "Call") return false;
    const AstNode* func = value->child("func");
    return func != nullptr && func->kind() == "Name" && get_id(*func) == "__cpp_include__";
}

namespace {

// `from .b import x` as the absolute import it means: a package is its `__init__.py`'s own module, any other module's
// is its parent. Descends into conditional-import arms (modules.md §9).
void resolve_relative_import(AstNode& stmt, const std::string& dotted_name, DiagnosticSink& diagnostics) {
    if (stmt.kind() == "If") {
        for (const char* arm : {"body", "orelse"}) {
            AstValue* stmts = stmt.get_mutable(arm);
            if (stmts == nullptr || !stmts->is_list()) continue;
            for (AstValue& v : stmts->as_list_mutable()) {
                if (v.is_node()) resolve_relative_import(v.as_node_mutable(), dotted_name, diagnostics);
            }
        }
        return;
    }
    const int64_t level = stmt.kind() == "ImportFrom" ? stmt.int_field("level").value_or(0) : 0;
    if (level == 0) return;
    const std::string& file = stmt.span().file;
    const size_t slash = file.find_last_of("/\\");
    const bool is_package = file.substr(slash == std::string::npos ? 0 : slash + 1) == "__init__.py";
    std::string package = dotted_name;
    for (int64_t i = is_package ? 1 : 0; i < level && !package.empty(); ++i) {
        const size_t dot = package.rfind('.');
        package = dot == std::string::npos ? "" : package.substr(0, dot);
    }
    if (package.empty()) {
        diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                 "relative import beyond the top-level package: '" + dotted_name + "' is not that deep in one",
                                 stmt.span());
        return;
    }
    const std::string module = stmt.string_field("module").value_or("");
    const auto replace_field = [&](const char* name, AstValue value) {
        if (AstValue* old = stmt.get_mutable(name)) {
            *old = std::move(value);
        } else {
            stmt.set_field(name, std::move(value));
        }
    };
    replace_field("module", AstValue(module.empty() ? package : package + "." + module));
    replace_field("level", AstValue(int64_t{0}));
}

}  // namespace

ModuleOutline extract_outline(AstNode module_ast, const std::string& dotted_name,
                              DiagnosticSink& diagnostics) {
    ModuleOutline outline(std::move(module_ast));
    outline.dotted_name = dotted_name;

    if (outline.ast.kind() != "Module") {
        diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                  "expected a Module root node, got '" + outline.ast.kind() + "'",
                                  outline.ast.span());
        return outline;
    }

    if (AstValue* body = outline.ast.get_mutable("body"); body != nullptr && body->is_list()) {
        for (AstValue& v : body->as_list_mutable()) {
            if (v.is_node()) resolve_relative_import(v.as_node_mutable(), dotted_name, diagnostics);
        }
    }
    canonicalize_compiler_markers(outline.ast, dotted_name, diagnostics);
    desugar_enum_cls(outline.ast);
    desugar_literal_types(outline.ast, diagnostics);

    // Pre-pass: collect local function names and syntactic import bindings so
    // decorator applications can be retained for S4 resolution. Import
    // contracts are not available until S4; imported names are therefore
    // recorded as candidates and rejected there if they are not decorators.
    std::set<std::string> module_fn_names;
    std::map<std::string, std::string> module_bindings;
    // Conditional-import arms (modules.md §9) are flattened in: every arm's bindings are candidates.
    std::vector<const AstNode*> prepass_stmts;
    std::function<void(const std::vector<AstValue>&)> collect = [&](const std::vector<AstValue>& stmts) {
        for (const AstValue& v : stmts) {
            if (!v.is_node()) continue;
            const AstNode& stmt = v.as_node();
            if (stmt.kind() == "If") {
                collect(stmt.list("body"));
                collect(stmt.list("orelse"));
            } else {
                prepass_stmts.push_back(&stmt);
            }
        }
    };
    collect(outline.ast.list("body"));
    for (const AstNode* stmt_ptr : prepass_stmts) {
        const AstNode& stmt = *stmt_ptr;
        if (stmt.kind() == "FunctionDef" || stmt.kind() == "AsyncFunctionDef") {
            module_fn_names.insert(stmt.string_field("name").value_or(""));
        } else if (stmt.kind() == "Import") {
            for (const AstValue& alias_value : stmt.list("names")) {
                if (!alias_value.is_node()) continue;
                const AstNode& alias = alias_value.as_node();
                std::string module = alias.string_field("name").value_or("");
                std::string local = alias.string_field("asname").value_or(module.substr(0, module.find('.')));
                if (!module.empty() && !local.empty()) module_bindings[local] = module;
            }
        } else if (stmt.kind() == "ImportFrom") {
            for (const AstValue& alias_value : stmt.list("names")) {
                if (!alias_value.is_node()) continue;
                const AstNode& alias = alias_value.as_node();
                std::string local = alias.string_field("asname").value_or(alias.string_field("name").value_or(""));
                if (!local.empty()) module_fn_names.insert(local);
            }
        }
    }

    walk_module_body(outline.ast, outline, diagnostics, module_fn_names, module_bindings);
    validate_natpy_glue_imports(outline, diagnostics);
    outline.fp_out = fnv1a_hash_local(canonical_outline_string(outline));
    return outline;
}

uint64_t compute_outline_fingerprint(const ModuleOutline& outline) {
    return fnv1a_hash_local(canonical_outline_string(outline));
}

void extract_import_statement(const AstNode& stmt, ModuleOutline& outline, DiagnosticSink& diagnostics) {
    if (stmt.kind() == "Import") {
        extract_import(stmt, outline, outline.imports);
    } else if (stmt.kind() == "ImportFrom") {
        extract_import_from(stmt, outline, outline.imports, diagnostics);
    }
}

}  // namespace natpy::frontend
