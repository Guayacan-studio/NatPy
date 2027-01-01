#include "outline.h"

#include "desugar_async.h"

#include "canonical_markers.h"
#include "desugar_enum_cls.h"
#include "desugar_literal.h"
#include "glue_call.h"

#include <algorithm>
#include <functional>
#include <set>

namespace natpy::frontend {

using natpy::diagnostics::Diagnostic;
using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;

namespace {

// ---- small AST-reading helpers ----------------------------------------

std::string get_id(const AstNode& node) { return node.string_field("id").value_or(""); }

// Matches `@name` and `@name(...)`. A compiler marker reaches here under its one canonical spelling, however the source
// spelled it (canonical_markers.h).
bool decorator_name_is(const AstNode& decorator, const std::string& name) {
    return decorator_callee(decorator).string_field("id") == name;
}

// The final callee component of a `@name`, `@name(...)`, `@module.name`, or
// `@module.name(...)` decorator. S4 uses the enclosing AST to resolve whether
// an Attribute callee is actually an imported module binding.
std::optional<std::string> decorator_callee_name(const AstNode& decorator) {
    const AstNode& callee = decorator_callee(decorator);
    return callee.string_field(callee.kind() == "Name" ? "id" : "attr");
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
           name == "lru_cache" || name == "cache";
}

// Extracts a custom decorator application from an AST node when its callee is
// a local/imported function candidate. Qualified module bindings are retained
// so S4 can resolve the decorator against the imported interface.
std::optional<DecoratorApplication> extract_decorator_application(
    const AstNode& decorator, const std::set<std::string>& module_fn_names,
    const std::map<std::string, std::string>& module_bindings) {
    std::optional<std::string> callee = decorator_callee_name(decorator);
    if (!callee.has_value()) return std::nullopt;
    if (is_recognized_compiler_decorator(*callee)) return std::nullopt;

    DecoratorApplication app;
    app.name = *callee;
    app.span = decorator.span();
    const AstNode& callee_node = decorator_callee(decorator);
    if (callee_node.kind() == "Attribute") {
        const AstNode& base = callee_node.node("value");
        if (base.kind() != "Name") return std::nullopt;
        auto module_it = module_bindings.find(get_id(base));
        if (module_it == module_bindings.end()) return std::nullopt;
        app.module = module_it->second;
        app.name = callee_node.string_field("attr").value_or("");
    } else if (module_fn_names.count(*callee) == 0) {
        return std::nullopt;
    }
    if (decorator.kind() == "Call") {
        for (const AstNode& a : decorator.nodes("args")) {
            DecoratorArg arg;
            arg.value = &a;
            arg.span = a.span();
            app.args.push_back(std::move(arg));
        }
        for (const AstNode& kw : decorator.nodes("keywords")) {
            DecoratorArg arg;
            arg.name = kw.string_field("arg");
            arg.value = &kw.node("value");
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
    for (const AstNode& deco_value : func_def.nodes("decorator_list")) {
        // `@x.setter` on `x` is the property's, also where an imported module is called `x`.
        if (deco_value.kind() == "Attribute" && get_id(deco_value.node("value")) == func_def.string_field("name")) continue;
        std::optional<DecoratorApplication> app =
            extract_decorator_application(deco_value, module_fn_names, module_bindings);
        if (app.has_value()) out.push_back(std::move(*app));
    }
}

std::optional<bool> constant_bool(const AstNode& node) {
    return node.kind() == "Constant" ? node.bool_field("value") : std::nullopt;
}

std::optional<std::string> constant_string(const AstNode& node) {
    return node.kind() == "Constant" ? node.string_field("value") : std::nullopt;
}

// The `undef_capture={"SYMBOL": type, ...}` of `__cpp_include__`: a type is `int`, `float` or `bool`, or None to only
// undefine the symbol. False for anything else.
bool read_undef_capture(const AstNode& dict, std::vector<CppIncludeCapture>& out) {
    if (dict.kind() != "Dict") return false;
    const std::vector<AstValue>& keys = dict.list("keys");
    const std::vector<AstValue>& values = dict.list("values");
    for (size_t i = 0; i < keys.size(); ++i) {
        const AstNode& type = values[i].as_node();
        const std::string type_name = get_id(type);
        const std::optional<std::string> symbol =
            keys[i].is_node() ? constant_string(keys[i].as_node()) : std::nullopt;  // a hole is `**mapping`
        if (symbol.value_or("").empty()) return false;
        CppIncludeCapture capture;
        capture.symbol = *symbol;
        if (type_name == "int" || type_name == "float" || type_name == "bool") {
            capture.cpp_type = type_name;
        } else if (!is_none_literal(type)) {
            return false;
        }
        out.push_back(std::move(capture));
    }
    return true;
}

// `__cpp_include__("header.h"[, undef_capture={"SYMBOL": type, ...}][, cpp_only=bool])`, the statement or the
// decorator; nullopt for any other argument (cpp-glue.md).
std::optional<CppIncludeSpec> interpret_cpp_include(const AstNode& call) {
    const std::vector<AstValue>& args = call.list("args");  // none on a bare `@__cpp_include__`
    const std::optional<std::string> header = args.size() == 1 ? constant_string(args[0].as_node()) : std::nullopt;
    if (!header.has_value()) return std::nullopt;
    CppIncludeSpec spec;
    spec.header = *header;
    for (const AstNode& kw : call.nodes("keywords")) {
        const std::string name = kw.string_field("arg").value_or("");
        const std::optional<bool> flag = constant_bool(kw.node("value"));
        if (name == "cpp_only" && flag.has_value()) {
            spec.cpp_only = *flag;
        } else if (name != "undef_capture" || !read_undef_capture(kw.node("value"), spec.undef_capture)) {
            return std::nullopt;
        }
    }
    return spec;
}

void report_malformed_cpp_include(const SourceSpan& span, DiagnosticSink& diagnostics) {
    diagnostics.emplace_back(Severity::Error, Stage::Outline,
                             "__cpp_include__() takes one string-literal header name, plus the optional 'undef_capture' "
                             "(a dict literal of symbol to int, float, bool or None) and 'cpp_only' (True or False) "
                             "keywords (docs/04-compiler-internals/cpp-glue.md)",
                             span);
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
    for (const AstNode& kw : decorator.nodes("keywords")) {
        std::optional<std::string> arg_name = kw.string_field("arg");
        std::optional<bool> b = constant_bool(kw.node("value"));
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
        } else if (*arg_name == "match_args") {
            info.match_args = *b;
        } else if (*arg_name == "kw_only" || *arg_name == "slots" || *arg_name == "weakref_slot") {
            if (*b) error("@dataclass option '" + *arg_name + "=True' is not supported", kw.span());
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
void interpret_dataclass_field_call(const AstNode& call, Field& field, DiagnosticSink& diagnostics) {
    field.field_call = &call;
    field.default_expr = nullptr;
    field.has_default = false;
    for (const AstNode& kw : call.nodes("keywords")) {
        std::string name = kw.string_field("arg").value_or("");
        const AstNode& value = kw.node("value");
        if (name == "default") {
            field.default_expr = &value;
            field.has_default = true;
        } else if (name == "default_factory") {
            field.default_factory = &value;
            field.has_default = true;
        } else if (name == "compare" || name == "repr" || name == "init" || name == "hash") {
            if (const std::optional<bool> flag = constant_bool(value)) {
                if (name == "hash") {
                    field.hash = *flag;
                } else {
                    (name == "compare" ? field.compare : name == "repr" ? field.repr : field.init) = *flag;
                }
            } else if (name != "hash" || !is_none_literal(value)) {  // `hash=None`, the default: as `compare`
                diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                         "field() option '" + name + "' must be a literal True or False (dataclasses.md §6)",
                                         kw.span());
            }
        }
    }
}

// ---- parameters ---------------------------------------------------------

void append_params(const AstNode& arguments, ParamKind kind, const std::string& field_name,
                    std::vector<Param>& out) {
    for (const AstNode& arg : arguments.nodes(field_name)) {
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
    const size_t first = combined.size() - defaults.size();
    for (size_t i = 0; i < defaults.size(); ++i) {
        combined[first + i].has_default = true;
        combined[first + i].default_expr = &defaults[i].as_node();
    }
}

void attach_kwonly_defaults(const AstNode& arguments, std::vector<Param>& kwonly_params) {
    const std::vector<AstValue>& kw_defaults = arguments.list("kw_defaults");
    for (size_t i = 0; i < kw_defaults.size(); ++i) {
        if (kw_defaults[i].is_null()) continue;  // no default for this kw-only param
        kwonly_params[i].has_default = true;
        kwonly_params[i].default_expr = &kw_defaults[i].as_node();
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
    for (const AstNode& tp : def_node.nodes("type_params")) {
        if (tp.kind() != "TypeVar") continue;  // ParamSpec/TypeVarTuple: not in scope
        TypeParamInfo info;
        info.name = tp.string_field("name").value_or("");
        const AstNode* bound = tp.child("bound");
        if (bound != nullptr && bound->kind() == "Tuple") {
            for (const AstNode& elt : bound->nodes("elts")) {
                info.constraints.push_back(&elt);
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
// nested `FunctionDef`/`Lambda`, since a nested
// function's own `yield` makes *that* function a generator, not the one
// being walked. Generic rather than a hand-written per-statement-kind walk
// (mirrors ast.h's own "one generic shape, not ~100 hand-written node
// classes" rationale) since a `yield` can be nested arbitrarily deep inside
// any expression/statement shape this compiler does or doesn't otherwise
// model (a comprehension's filter, a call argument, ...).
bool subtree_contains_yield(const AstNode& node) {
    const std::string& k = node.kind();
    if (k == "Yield" || k == "YieldFrom") return true;
    if (k == "FunctionDef" || k == "Lambda") return false;
    return any_child(node, [&](const AstNode& c) { return subtree_contains_yield(c); });
}

// FunctionSig::uses_cls_value: any occurrence of `cls` other than the receiver of a plain attribute read.
bool subtree_uses_cls_value(const AstNode& node, const std::string& cls) {
    const std::string& k = node.kind();
    if (k == "Name") return get_id(node) == cls;
    if (k == "Attribute" && node.node("value").kind() == "Name") return false;
    if (k == "Call" && node.node("func").kind() == "Attribute" && get_id(node.node("func").node("value")) == cls) return true;
    return any_child(node, [&](const AstNode& c) { return subtree_uses_cls_value(c, cls); });
}

// FunctionSig::super_calls: every `super().<name>` in `node`, not descending into a nested def.
void collect_super_calls(const AstNode& node, std::vector<std::string>& out) {
    const std::string& k = node.kind();
    if (k == "FunctionDef") return;
    if (k == "Attribute") {
        const AstNode& value = node.node("value");
        if (value.kind() == "Call" && value.node("func").string_field("id") == "super" &&
            value.list("args").empty()) {
            std::string attr = node.string_field("attr").value_or("");
            if (std::find(out.begin(), out.end(), attr) == out.end()) out.push_back(attr);
        }
    }
    for_each_child(node, [&](const AstNode& c) { collect_super_calls(c, out); });
}

bool function_body_contains_yield(const AstNode& func_def) {
    for (const AstNode& v : func_def.nodes("body")) {
        if (subtree_contains_yield(v)) return true;
    }
    return false;
}

// Rebound-name detection (Param::is_reassigned_in_body): a generic recursive
// walk mirroring subtree_contains_yield's own shape/rationale (generic over
// node fields, not a hand-written per-statement-kind walk, so it finds a
// rebind nested arbitrarily deep in `if`/`while`/`for`/`try` alike) -- stops
// at (does not descend into) a nested FunctionDef/Lambda,
// since that introduces its own scope; a same-named rebind in there doesn't
// touch the outer parameter binding. Collects a bare-`Name` `Assign` target,
// an `AugAssign`/`AnnAssign` bare-`Name` target, a `For` loop's, a walrus's and a pattern's captures
// -- the same rebind shapes collect_direct_rebind_targets
// (sema/checker.cpp) recognizes, but recursing into nested blocks (this one
// doesn't need checker.cpp's own single-statement-list-at-a-time restriction,
// since it only needs "does this rebind happen anywhere", not per-statement
// closure-capture diagnostics).
void collect_rebound_names(const AstNode& node, std::set<std::string>& out) {
    const std::string& k = node.kind();
    if (k == "FunctionDef" || k == "Lambda") return;
    if (k == "Assign") {
        for (const AstNode& tv : node.nodes("targets")) {
            if (tv.kind() == "Name") out.insert(get_id(tv));
        }
    } else if (k == "AugAssign" || k == "AnnAssign" || k == "For" || k == "NamedExpr") {
        if (const AstNode& target = node.node("target"); target.kind() == "Name") out.insert(get_id(target));
    } else if (const std::optional<std::string> captured = captured_name(node)) {
        out.insert(*captured);
    }
    for_each_child(node, [&](const AstNode& c) { collect_rebound_names(c, out); });
}

std::set<std::string> function_body_rebound_names(const AstNode& func_def) {
    std::set<std::string> out;
    for (const AstNode& v : func_def.nodes("body")) {
        collect_rebound_names(v, out);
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
        const AstNode& root = access_root(target);
        if (root.kind() == "Name") out.insert(get_id(root));
    } else if (k == "Tuple" || k == "List") {
        for (const AstNode& e : target.nodes("elts")) {
            collect_written_target_roots(e, true, out);
        }
    } else {  // Starred
        collect_written_target_roots(target.node("value"), true, out);
    }
}

// Mirrors collect_rebound_names' walk (and its stop at a nested scope), collecting
// collect_written_target_roots of every store target.
void collect_mutated_names(const AstNode& node, std::set<std::string>& out) {
    const std::string& k = node.kind();
    if (k == "FunctionDef" || k == "Lambda" || k == "comprehension") return;
    if (k == "Assign" || k == "Delete") {
        for (const AstNode& tv : node.nodes("targets")) {
            collect_written_target_roots(tv, false, out);
        }
    } else if (k == "AugAssign" || k == "AnnAssign" || k == "For") {
        collect_written_target_roots(node.node("target"), false, out);
    } else if (k == "withitem") {
        if (const AstNode* t = node.child("optional_vars")) collect_written_target_roots(*t, false, out);
    }
    for_each_child(node, [&](const AstNode& c) { collect_mutated_names(c, out); });
}

std::set<std::string> function_body_mutated_names(const AstNode& func_def) {
    std::set<std::string> out;
    for (const AstNode& v : func_def.nodes("body")) {
        collect_mutated_names(v, out);
    }
    return out;
}

// `@__noexcept__` (On), `@__noexcept__(True)` (On) or `@__noexcept__(False)` (Off).
void fold_noexcept_decorator(const AstNode& deco, FunctionSig& sig) {
    sig.noexcept_spec = NoexceptSpec::On;
    if (deco.kind() != "Call") return;
    const std::vector<AstValue>& args = deco.list("args");
    std::optional<bool> flag =
        args.size() == 1 ? constant_bool(args[0].as_node()) : std::nullopt;
    if (!flag.has_value() || !deco.list("keywords").empty()) {
        sig.noexcept_malformed = true;
        return;
    }
    sig.noexcept_spec = *flag ? NoexceptSpec::On : NoexceptSpec::Off;
}

// `@lru_cache`, `@lru_cache(...)`, `@cache`: folds the decorator into `sig`'s lru-cache fields. Returns false when
// `deco` is not one of those.
bool fold_lru_cache_decorator(const AstNode& deco, FunctionSig& sig) {
    const std::string name = decorator_callee(deco).string_field("id").value_or("");
    if (name != "lru_cache" && name != "cache") return false;
    sig.is_lru_cached = true;
    sig.lru_cache_maxsize = name == "cache" ? -1 : 128;
    if (deco.kind() != "Call") return true;
    if (name == "cache") {
        sig.lru_cache_malformed = true;  // `cache` takes no arguments
        return true;
    }
    auto set_maxsize = [&](const AstNode& value) {
        // An int constant is never negative: `-1` is a UnaryOp.
        if (const std::optional<int64_t> size = value.int_field("value")) {
            sig.lru_cache_maxsize = *size;
        } else if (is_none_literal(value)) {
            sig.lru_cache_maxsize = -1;
        } else {
            sig.lru_cache_malformed = true;
        }
    };
    // `typed=False` is the default; there is nothing to record.
    auto check_typed = [&](const AstNode& value) {
        if (constant_bool(value) != std::optional<bool>(false)) sig.lru_cache_malformed = true;
    };
    const std::vector<AstValue>& args = deco.list("args");
    if (args.size() > 2) sig.lru_cache_malformed = true;
    if (!args.empty()) set_maxsize(args[0].as_node());
    if (args.size() == 2) check_typed(args[1].as_node());
    for (const AstNode& kw : deco.nodes("keywords")) {
        const std::string arg = kw.string_field("arg").value_or("");
        if (arg == "maxsize") {
            set_maxsize(kw.node("value"));
        } else if (arg == "typed") {
            check_typed(kw.node("value"));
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
    const AstNode& args = func_def.node("args");
    sig.params = extract_params(args);
    {
        std::set<std::string> rebound = function_body_rebound_names(func_def);
        std::set<std::string> mutated = function_body_mutated_names(func_def);
        for (Param& p : sig.params) {
            p.is_reassigned_in_body = rebound.count(p.name) > 0;
            p.is_mutated_in_body = mutated.count(p.name) > 0;
        }
    }
    sig.return_type = func_def.child("returns");
    sig.is_async = is_async_def(func_def);
    const bool yields = function_body_contains_yield(func_def);
    sig.is_generator = yields && !sig.is_async;
    sig.is_async_generator = yields && sig.is_async;
    for (const AstNode& v : func_def.nodes("body")) {
        collect_super_calls(v, sig.super_calls);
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
    for (const AstNode& deco : func_def.nodes("decorator_list")) {
        if (decorator_name_is(deco, "property")) {
            sig.property_kind = PropertyKind::Getter;
        } else if (deco.kind() == "Attribute") {
            std::string attr = deco.string_field("attr").value_or("");
            if (get_id(deco.node("value")) == sig.name) {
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
    sig.has_own_body = overload_stub_has_own_body(func_def);
    for (const AstNode& deco : func_def.nodes("decorator_list")) {
        if (decorator_name_is(deco, "staticmethod")) {
            sig.is_static = true;
        } else if (decorator_name_is(deco, "classmethod")) {
            sig.is_classmethod = true;
            if (!sig.params.empty()) {
                for (const AstNode& v : func_def.nodes("body")) {
                    if (subtree_uses_cls_value(v, sig.params[0].name)) sig.uses_cls_value = true;
                }
            }
        } else if (decorator_name_is(deco, "overload")) {
            sig.is_overload = true;
        } else if (decorator_name_is(deco, "abstractmethod")) {
            sig.is_abstract = true;
        } else if (decorator_name_is(deco, "final")) {
            sig.is_final = true;
        } else if (decorator_name_is(deco, "__inline__")) {
            sig.is_inline = true;
        } else if (decorator_name_is(deco, "__noexcept__")) {
            fold_noexcept_decorator(deco, sig);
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

// The value the class-body statement `item` gives `__match_args__`, annotated or not; nullptr for any other statement.
const AstNode* match_args_value(const AstNode& item) {
    const bool annotated = item.kind() == "AnnAssign";
    if (!annotated && item.kind() != "Assign") return nullptr;
    const AstNode& target = annotated ? item.node("target") : item.list("targets")[0].as_node();
    return target.string_field("id") == "__match_args__" ? item.child("value") : nullptr;
}

std::vector<std::string> read_match_args(const AstNode& value, DiagnosticSink& diagnostics) {
    std::vector<std::string> names;
    bool literal = value.kind() == "Tuple";
    for (const AstNode& e : value.nodes("elts")) {
        names.push_back(constant_string(e).value_or(""));
        literal = literal && !names.back().empty();
    }
    if (!literal) {
        diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                 "'__match_args__' must be a tuple of attribute names written as string literals: class patterns "
                                 "read it at compile time (pattern-matching.md §6)",
                                 value.span());
    }
    return names;
}

ClassDecl extract_class(const AstNode& class_def, const std::set<std::string>& module_fn_names,
                        const std::map<std::string, std::string>& module_bindings, DiagnosticSink& diagnostics) {
    ClassDecl decl;
    decl.name = class_def.string_field("name").value_or("");
    decl.span = class_def.span();
    decl.type_params = extract_type_params(class_def);

    for (const AstNode& base_value : class_def.nodes("bases")) {
        decl.bases.push_back(&base_value);
    }

    for (const AstNode& deco : class_def.nodes("decorator_list")) {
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
            if (std::optional<CppIncludeSpec> spec = interpret_cpp_include(deco)) {
                decl.cpp_includes.push_back(std::move(*spec));
            } else {
                report_malformed_cpp_include(deco.span(), diagnostics);
            }
        } else if (decorator_name_is(deco, "__instantiate__")) {
            decl.instantiate_malformed = deco.list("args").empty() || !deco.list("keywords").empty();
            for (const AstNode& text : deco.nodes("args")) {
                decl.instantiations.push_back(constant_string(text).value_or(""));
                if (decl.instantiations.back().empty()) decl.instantiate_malformed = true;
            }
        }
    }

    std::map<std::string, std::vector<FunctionSig>> pending_overloads;
    for (const AstNode& item : class_def.nodes("body")) {
        if (item.kind() == "FunctionDef") {
            FunctionSig method = extract_function_sig(item, module_fn_names, module_bindings);
            if (!method.is_static && (method.params.empty() || method.params[0].kind > ParamKind::VarArg)) {
                diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                         "method '" + item.string_field("name").value_or("") + "' of class '" + decl.name +
                                             "' takes no 'self': a method's first parameter is the instance, a "
                                             "@classmethod's the class -- add it, or decorate the method with @staticmethod",
                                         item.span());
            }
            std::optional<FunctionSig> sig = fold_overload_stub(std::move(method), pending_overloads);
            if (sig.has_value()) decl.methods.push_back(std::move(*sig));
        } else if (const AstNode* match_args = match_args_value(item)) {
            decl.match_args = read_match_args(*match_args, diagnostics);
        } else if (item.kind() == "AnnAssign" && item.node("target").kind() == "Name") {
            Field field;
            field.name = get_id(item.node("target"));
            field.type = &item.node("annotation");
            field.is_final = final_annotation_kind(field.type) != FinalAnnotation::None;
            field.default_expr = item.child("value");
            field.has_default = field.default_expr != nullptr;
            if (field.default_expr != nullptr && is_dataclass_field_call(*field.default_expr)) {
                interpret_dataclass_field_call(*field.default_expr, field, diagnostics);
            }
            field.span = item.span();
            decl.fields.push_back(std::move(field));
        } else if (item.kind() == "Expr" && item.node("value").kind() == "Constant") {
            // A docstring or `...`.
        } else if (std::optional<GlueCall> glue = item.kind() == "Expr" ? glue_call(item.node("value")) : std::nullopt) {
            // `__emit_cpp__("raw C++ text")` (docs/04-compiler-internals/cpp-glue.md). S5 walks no class body, so its
            // form is checked here.
            const AstNode& call = item.node("value");
            const std::vector<AstValue>& args = call.list("args");
            if (args.size() == 1 && constant_string(args[0].as_node()).has_value() && call.list("keywords").empty()) {
                decl.emit_cpp.push_back(glue->text);
            } else {
                diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                         "__emit_cpp__() in a class body declares C++ members: it takes the text alone, one "
                                         "string literal",
                                         call.span());
            }
        } else if (item.kind() == "Assign" && item.list("targets").size() == 1 &&
                   item.list("targets")[0].as_node().kind() == "Name") {
            // An Enum's member `NAME = <value>` (value-vs-reference.md §7), captured in every class: only S4 knows
            // which one is an Enum, and rejects it in another.
            ClassDecl::EnumMember member;
            member.name = get_id(item.list("targets")[0].as_node());
            member.value = &item.node("value");
            member.span = item.span();
            decl.enum_members.push_back(std::move(member));
        } else if (item.kind() == "TypeAlias") {
            // Same extraction as the module-level form (ClassDecl::type_aliases).
            extract_type_alias(item, decl.type_aliases);
        } else if (item.kind() != "Pass") {
            diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                     "this statement in the body of class '" + decl.name +
                                         "' is not supported: a class body only declares -- methods, annotated names, type "
                                         "aliases and the 'NAME = value' members of an Enum, one per statement "
                                         "(classes-inheritance.md §4b)",
                                     item.span());
        }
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
        const std::string prop_name = m.name.substr(std::string("__natpy_get_").size());  // the three are as long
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
    // scope-triage.md: there is no introspection, same reasoning as
    // `sys`/`os`). `copy` joins for the same reason `dataclasses` does:
    // `deepcopy` is a leaf compiler intrinsic recognized purely by its bare
    // call-site name (sema/checker.cpp's type_of_call, runtime/python/
    // natpy_stdlib/copy.py) -- `from copy import deepcopy` has nothing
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

void extract_import(const AstNode& import_node, std::vector<ImportDecl>& out) {
    for (const AstNode& alias : import_node.nodes("names")) {
        std::string module = alias.string_field("name").value_or("");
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
        for (const AstNode& alias : import_from_node.nodes("names")) {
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
    decl.span = import_from_node.span();
    for (const AstNode& alias : import_from_node.nodes("names")) {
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
    info.name = get_id(stmt.node("name"));
    info.value = &stmt.node("value");
    info.span = stmt.span();
    info.type_params = extract_type_params(stmt);
    out.push_back(std::move(info));
}

// A direct int/bool literal: `Constant` int/bool, or `-<int>` (CPython parses a negative literal
// as UnaryOp(USub, Constant)).
std::optional<LiteralConst> int_or_bool_literal(const AstNode& node) {
    if (node.kind() == "UnaryOp") {
        const std::optional<int64_t> magnitude = node.node("operand").int_field("value");
        if (node.node("op").kind() != "USub" || !magnitude.has_value()) return std::nullopt;
        return LiteralConst{-*magnitude, false};
    }
    // Of all nodes only a Constant holds a bool or an int as its `value`.
    if (std::optional<bool> b = node.bool_field("value")) return LiteralConst{*b ? 1 : 0, true};
    if (std::optional<int64_t> i = node.int_field("value")) return LiteralConst{*i, false};
    return std::nullopt;
}

// modules.md §9: only `Final` / `Final[int]` / `Final[bool]` bound to a direct int/bool literal
// is a constant a conditional import may read. `Final[bool]` takes only a bool literal.
std::optional<LiteralConst> literal_final_value(TypeExpr annotation, const AstNode* value) {
    FinalAnnotation kind = final_annotation_kind(annotation);
    if (kind == FinalAnnotation::None || value == nullptr) return std::nullopt;
    std::optional<LiteralConst> lit = int_or_bool_literal(*value);
    if (!lit.has_value() || kind == FinalAnnotation::Bare) return lit;
    const std::string inner = get_id(annotation->node("slice"));
    return inner == "int" || (inner == "bool" && lit->is_bool) ? lit : std::nullopt;
}

void extract_module_var(const AstNode& stmt, std::vector<ModuleVar>& out, DiagnosticSink& diagnostics) {
    const AstNode& target = stmt.node("target");
    if (target.kind() != "Name") {
        diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                 "an annotation at module top level declares a variable, so its target must be a name",
                                 target.span());
        return;
    }
    ModuleVar var;
    var.name = get_id(target);
    var.type = &stmt.node("annotation");
    var.value = stmt.child("value");
    var.literal_final_value = literal_final_value(var.type, var.value);
    var.span = stmt.span();
    out.push_back(std::move(var));
}

// A conditional-import condition (modules.md §9): int/bool literals, imported constant names
// (`X` or `mod.X`), comparisons, `and`/`or`/`not`. Names are resolved and the value computed by
// S2.6 (graph/conditional_imports.cpp); S2 only checks the shape.
void validate_import_condition(const AstNode& node, DiagnosticSink& diagnostics) {
    static const std::set<std::string> kComparisons = {"Eq", "NotEq", "Lt", "LtE", "Gt", "GtE"};
    const std::string& kind = node.kind();
    bool ok = kind == "Name" || int_or_bool_literal(node).has_value();
    if (kind == "Attribute") {
        const AstNode* base = &node;
        while (base->kind() == "Attribute") base = &base->node("value");
        ok = base->kind() == "Name";
    } else if (kind == "UnaryOp" && node.node("op").kind() == "Not") {
        ok = true;
        validate_import_condition(node.node("operand"), diagnostics);
    } else if (kind == "BoolOp") {
        ok = true;
        for (const AstNode& v : node.nodes("values")) validate_import_condition(v, diagnostics);
    } else if (kind == "Compare") {
        const NodeRange ops = node.nodes("ops");
        ok = std::all_of(ops.begin(), ops.end(), [](const AstNode& op) { return kComparisons.count(op.kind()) != 0; });
        validate_import_condition(node.node("left"), diagnostics);
        for (const AstNode& v : node.nodes("comparators")) validate_import_condition(v, diagnostics);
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
    validate_import_condition(if_node.node("test"), diagnostics);
    for (const char* field : {"body", "orelse"}) {
        for (const AstNode& stmt : if_node.nodes(field)) {
            if (stmt.kind() == "If") {
                validate_conditional_import_block(stmt, diagnostics);
            } else if (stmt.kind() == "Import" || stmt.kind() == "ImportFrom") {
                // The cpp-glue mandatory-import check runs in S2, before an arm is selected.
                bool imports_natpy = stmt.string_field("module") == "natpy";
                for (const AstNode& alias : stmt.nodes("names")) {
                    if (stmt.kind() == "Import" && alias.string_field("name") == "natpy") imports_natpy = true;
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
        for (const AstNode& v : if_node.nodes(field)) {
            const std::string& kind = v.kind();
            if (kind == "If") {
                scan_conditional_arms(v, arms);
            } else {
                (kind == "Import" || kind == "ImportFrom" ? arms.any_import : arms.any_other) = true;
            }
        }
    }
}

// A module-level `if` that selects no import is a program's code, not a conditional import: `if __name__ == ...:`.
void report_module_level_if(const AstNode& if_node, DiagnosticSink& diagnostics) {
    const AstNode& test = if_node.node("test");
    const bool main_guard = test.kind() == "Compare" && test.node("left").string_field("id") == "__name__";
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
// FunctionDef, AnnAssign (the only spelling of a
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
    // CPython keeps the last definition of a name; C++ would get them all (two functions or two classes are one already,
    // drop_replaced_definitions). An implementation after its `@overload`
    // signatures is one definition with them.
    std::map<std::string, SourceSpan> defined;
    const auto define = [&](const auto& decl) {
        const auto [earlier, added] = defined.emplace(decl.name, decl.span);
        if (added) return;
        diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                 "'" + decl.name + "' is already defined at line " + std::to_string(*earlier->second.line) +
                                     ": this definition would replace it, so remove one of them",
                                 decl.span);
    };
    for (const AstNode& stmt : module_node.nodes("body")) {
        const std::string& kind = stmt.kind();
        bool is_first = !seen_first_stmt;
        seen_first_stmt = true;

        if (is_first && kind == "Expr") {
            const AstNode& value = stmt.node("value");
            if (constant_string(value).has_value()) {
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
                extract_import(stmt, outline.imports);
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
        const AstNode* call = kind == "Expr" && stmt.node("value").kind() == "Call" ? &stmt.node("value") : nullptr;
        if (call != nullptr && call->node("func").string_field("id") == "__cpp_include__") {
            std::optional<CppIncludeSpec> spec = interpret_cpp_include(*call);
            if (!spec.has_value()) {
                report_malformed_cpp_include(stmt.span(), diagnostics);
            } else {
                require_natpy_symbol(outline, "__cpp_include__", stmt.span(), diagnostics);
                outline.cpp_includes.push_back(std::move(*spec));
            }
            continue;
        }
        seen_non_import = true;

        if (kind == "ClassDef") {
            outline.classes.push_back(extract_class(stmt, module_fn_names, module_bindings, diagnostics));
            define(outline.classes.back());
        } else if (kind == "FunctionDef") {
            std::optional<FunctionSig> sig =
                fold_overload_stub(extract_function_sig(stmt, module_fn_names, module_bindings), pending_overloads);
            if (sig.has_value()) {
                define(*sig);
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
            define(outline.type_aliases.back());
        } else if (kind == "AnnAssign") {
            extract_module_var(stmt, outline.variables, diagnostics);
            if (stmt.node("target").kind() == "Name") define(outline.variables.back());
        } else if (kind == "Assign") {
            // `__all__` only lists what `import *`, which NatPy has not, would take.
            const std::vector<AstValue>& targets = stmt.list("targets");
            if (targets.size() == 1 && targets[0].as_node().string_field("id") == "__all__") continue;
            diagnostics.emplace_back(
                Severity::Error, Stage::Outline,
                "module-level variable must have a type annotation (`name: Type = ...`); "
                "bare assignment is not allowed at module top level (a type alias is `type name = ...`)",
                stmt.span());
        } else if (kind == "Match") {
            diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                     "'match' is not allowed at module top level, which only declares: run it from a function, the "
                                     "program's being 'def __main__() -> int' (modules.md §6)",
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

}  // namespace

bool overload_stub_has_own_body(const AstNode& func_def) {
    for (const AstNode& stmt : func_def.nodes("body")) {
        const bool stub = stmt.kind() == "Pass" || (stmt.kind() == "Expr" && constant_string(stmt.node("value")).has_value());
        if (!stub) return true;
    }
    return false;
}

namespace {

// `from .b import x` as the absolute import it means: a package is its `__init__.py`'s own module, any other module's
// is its parent. Descends into conditional-import arms (modules.md §9).
void resolve_relative_import(AstNode& stmt, const std::string& dotted_name, DiagnosticSink& diagnostics) {
    if (stmt.kind() == "If") {
        for (const char* arm : {"body", "orelse"}) {
            for (AstValue& v : stmt.field(arm).as_list_mutable()) {
                resolve_relative_import(v.as_node_mutable(), dotted_name, diagnostics);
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
    for (int64_t i = is_package ? 1 : 0; i < level; ++i) {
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
    stmt.field("module") = AstValue(module.empty() ? package : package + "." + module);
    stmt.field("level") = AstValue(int64_t{0});
}

// A function or class defined again replaces the earlier one before anything runs: drops that one, which no C++ is for.
void drop_replaced_definitions(AstNode& module_ast) {
    std::set<std::string> later;  // kind and name
    std::set<std::string> replaced;
    std::vector<AstValue>& stmts = module_ast.field("body").as_list_mutable();
    for (size_t i = stmts.size(); i-- > 0;) {
        const AstNode& stmt = stmts[i].as_node();
        if (stmt.kind() != "FunctionDef" && stmt.kind() != "ClassDef") continue;
        const std::vector<AstValue>& decorators = stmt.list("decorator_list");
        const bool signature = std::any_of(decorators.begin(), decorators.end(),
                                           [](const AstValue& d) { return decorator_name_is(d.as_node(), "overload"); });
        const std::string key = stmt.kind() + " " + stmt.string_field("name").value_or("");
        if (!signature && !later.insert(key).second) replaced.insert(key);
        if (replaced.count(key) != 0) stmts.erase(stmts.begin() + static_cast<std::ptrdiff_t>(i));
    }
}

}  // namespace

ModuleOutline extract_outline(AstNode module_ast, const std::string& dotted_name,
                              DiagnosticSink& diagnostics) {
    ModuleOutline outline(std::move(module_ast));
    outline.dotted_name = dotted_name;

    for (AstValue& v : outline.ast.field("body").as_list_mutable()) {
        resolve_relative_import(v.as_node_mutable(), dotted_name, diagnostics);
    }
    canonicalize_compiler_markers(outline.ast, dotted_name, diagnostics);
    drop_replaced_definitions(outline.ast);
    desugar_enum_cls(outline.ast);
    desugar_literal_types(outline.ast, diagnostics);

    // Pre-pass: collect local function names and syntactic import bindings so
    // decorator applications can be retained for S4 resolution. Import
    // contracts are not available until S4; imported names are therefore
    // recorded as candidates and rejected there if they are not decorators.
    std::set<std::string> module_fn_names;
    std::map<std::string, std::string> module_bindings;
    // Conditional-import arms (modules.md §9) are flattened in: every arm's bindings are candidates.
    std::function<void(const NodeRange&)> collect = [&](const NodeRange& stmts) {
        for (const AstNode& stmt : stmts) {
            if (stmt.kind() == "If") {
                collect(stmt.nodes("body"));
                collect(stmt.nodes("orelse"));
            } else if (stmt.kind() == "FunctionDef") {
                module_fn_names.insert(stmt.string_field("name").value_or(""));
            } else if (stmt.kind() == "Import") {
                for (const AstNode& alias : stmt.nodes("names")) {
                    const std::string module = alias.string_field("name").value_or("");
                    module_bindings[alias.string_field("asname").value_or(module.substr(0, module.find('.')))] = module;
                }
            } else if (stmt.kind() == "ImportFrom") {
                for (const AstNode& alias : stmt.nodes("names")) {
                    module_fn_names.insert(alias.string_field("asname").value_or(alias.string_field("name").value_or("")));
                }
            }
        }
    };
    collect(outline.ast.nodes("body"));

    walk_module_body(outline.ast, outline, diagnostics, module_fn_names, module_bindings);
    validate_natpy_glue_imports(outline, diagnostics);
    return outline;
}

void extract_import_statement(const AstNode& stmt, ModuleOutline& outline, DiagnosticSink& diagnostics) {
    if (stmt.kind() == "Import") {
        extract_import(stmt, outline.imports);
    } else {
        extract_import_from(stmt, outline, outline.imports, diagnostics);
    }
}

}  // namespace natpy::frontend
