#include "decorators.h"

namespace natpy::sema {

using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;
using natpy::frontend::AstNode;
using natpy::frontend::AstValue;

namespace {

std::string get_id(const AstNode& node) { return node.string_field("id").value_or(""); }

bool is_name(const AstNode& node, const std::string& name) {
    return node.kind() == "Name" && get_id(node) == name;
}

bool is_none(const AstNode* node) {
    if (node == nullptr) return false;
    if (node->kind() == "Name" && get_id(*node) == "None") return true;
    if (node->kind() == "Constant") {
        const AstValue* v = node->get("value");
        return v != nullptr && v->is_null();
    }
    return false;
}

// `Callable[<pspec>, <typevar>]` -- a Subscript whose base is the bare name
// `Callable` and whose slice is a 2-element Tuple of two bare Names.
bool is_callable_pspec(const AstNode& node, const std::string& pspec, const std::string& typevar) {
    if (node.kind() != "Subscript") return false;
    const AstNode* base = node.child("value");
    const AstNode* slice = node.child("slice");
    if (base == nullptr || slice == nullptr || !is_name(*base, "Callable")) return false;
    if (slice->kind() != "Tuple") return false;
    const std::vector<AstValue>& elts = slice->list("elts");
    if (elts.size() != 2 || !elts[0].is_node() || !elts[1].is_node()) return false;
    return is_name(elts[0].as_node(), pspec) && is_name(elts[1].as_node(), typevar);
}

// `X | None` -- a BinOp whose operator is BitOr, left `X`, right bare `None`.
const AstNode* union_none_lhs(const AstNode& node) {
    if (node.kind() != "BinOp") return nullptr;
    const AstNode* op = node.child("op");
    const AstNode* left = node.child("left");
    const AstNode* right = node.child("right");
    if (op == nullptr || op->kind() != "BitOr") return nullptr;
    if (!is_none(right)) return nullptr;
    return left;
}

// `P.args` / `P.kwargs` attribute-of-bare-name shapes.
bool is_pspec_attr(const AstNode& node, const std::string& pspec, const std::string& attr) {
    if (node.kind() != "Attribute") return false;
    const AstNode* value = node.child("value");
    if (value == nullptr || !is_name(*value, pspec)) return false;
    return node.string_field("attr").value_or("") == attr;
}

const std::set<std::string> kMetadataAttrs = {"__name__", "__qualname__", "__module__", "__doc__"};

// Walks a statement subtree collecting `func_param.<metadata>` attribute
// reads into `out` (function-decorators.md §10). Descends into every child
// field (Call args before the value node, f-string JoinedStr pieces, subscript
// slices, ...), not just the statement-level `body`/`orelse` lists, so a read
// buried in an arbitrary wrapper expression (e.g. `print(f"running {f.__name__}")`)
// is still found.
void collect_metadata_reads(const AstNode& node, const std::string& func_param, std::set<std::string>& out) {
    if (node.kind() == "Attribute") {
        const AstNode* value = node.child("value");
        std::string attr = node.string_field("attr").value_or("");
        if (value != nullptr && is_name(*value, func_param) && kMetadataAttrs.count(attr) != 0) {
            out.insert(attr);
            return;  // do not descend into the receiver (a bare name)
        }
    }
    for (const auto& [field_name, field_value] : node.fields()) {
        (void)field_name;
        if (field_value.is_node()) {
            collect_metadata_reads(field_value.as_node(), func_param, out);
        } else if (field_value.is_list()) {
            for (const AstValue& v : field_value.as_list()) {
                if (v.is_node()) collect_metadata_reads(v.as_node(), func_param, out);
            }
        }
    }
}

struct WrapperParamInfo {
    std::string args_name;
    std::string kwargs_name;
    const AstNode* node;
};

// Validates the innermost `wrapper(*args: P.args, **kwargs: P.kwargs) -> R`
// shape (function-decorators.md §3 rules 4-5). Returns the schema fields it
// discovers, or nullopt with a diagnostic on violation.
std::optional<WrapperParamInfo> validate_wrapper(const AstNode& wrapper_def, const std::string& func_param,
                                                 const std::string& pspec, const std::string& typevar,
                                                 DiagnosticSink& diagnostics) {
    // `@wraps(<func_param>)` must decorate the wrapper.
    bool has_wraps = false;
    for (const AstValue& d_value : wrapper_def.list("decorator_list")) {
        if (!d_value.is_node()) continue;
        const AstNode& d = d_value.as_node();
        if (d.kind() != "Call") continue;
        const AstNode* df = d.child("func");
        if (df == nullptr || !is_name(*df, "wraps")) continue;
        const std::vector<AstValue>& args = d.list("args");
        if (args.size() == 1 && args[0].is_node() && is_name(args[0].as_node(), func_param)) has_wraps = true;
    }
    if (!has_wraps) {
        diagnostics.emplace_back(
            Severity::Error, Stage::Resolve,
            "decorator wrapper '" + wrapper_def.string_field("name").value_or("?") +
                "' is missing the mandatory '@wraps(" + func_param + ")' decorator "
                "(function-decorators.md §3)",
            wrapper_def.span());
        return std::nullopt;
    }

    const AstNode* args = wrapper_def.child("args");
    if (args == nullptr) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "decorator wrapper has no parameter list", wrapper_def.span());
        return std::nullopt;
    }
    if (!args->list("posonlyargs").empty() || !args->list("args").empty() || !args->list("kwonlyargs").empty()) {
        diagnostics.emplace_back(
            Severity::Error, Stage::Resolve,
            "decorator wrapper must declare exactly '*args: " + pspec +
                ".args' and '**kwargs: " + pspec + ".kwargs' and nothing else (function-decorators.md §3)",
            wrapper_def.span());
        return std::nullopt;
    }
    const AstNode* vararg = args->child("vararg");
    const AstNode* kwarg = args->child("kwarg");
    if (vararg == nullptr || kwarg == nullptr) {
        diagnostics.emplace_back(
            Severity::Error, Stage::Resolve,
            "decorator wrapper must declare exactly '*args: " + pspec +
                ".args' and '**kwargs: " + pspec + ".kwargs' and nothing else (function-decorators.md §3)",
            wrapper_def.span());
        return std::nullopt;
    }
    std::string args_param = vararg->string_field("arg").value_or("");
    std::string kwargs_param = kwarg->string_field("arg").value_or("");
    if (args_param.empty() || kwargs_param.empty() ||
        !is_pspec_attr(*vararg->child("annotation"), pspec, "args") ||
        !is_pspec_attr(*kwarg->child("annotation"), pspec, "kwargs")) {
        diagnostics.emplace_back(
            Severity::Error, Stage::Resolve,
            "decorator wrapper must declare exactly '*args: " + pspec +
                ".args' and '**kwargs: " + pspec + ".kwargs' and nothing else (function-decorators.md §3)",
            wrapper_def.span());
        return std::nullopt;
    }
    const AstNode* returns = wrapper_def.child("returns");
    if (returns == nullptr || !is_name(*returns, typevar)) {
        diagnostics.emplace_back(
            Severity::Error, Stage::Resolve,
            "decorator wrapper must declare return type '" + typevar +
                "' (the decorator's TypeVar; function-decorators.md §3)",
            wrapper_def.span());
        return std::nullopt;
    }
    WrapperParamInfo info;
    info.args_name = args_param;
    info.kwargs_name = kwargs_param;
    info.node = &wrapper_def;
    return info;
}

}  // namespace

// The name the innermost wrapper body uses for its callable parameter
// (`func` in shape A, `actual_func` in shape B, function-decorators.md
// §3/§5). The wrapper itself declares only `(*args: P.args, **kwargs:
// P.kwargs)` -- it has no ordinary parameter list -- so the callable is a
// free variable bound by an *enclosing* def (the decorator itself in shape
// A, the nested `decorador` in shape B). The one place that always names
// it is the mandatory `@wraps(<name>)` marker on the innermost wrapper, so
// that is what is read here (falling back to the decorator's own top-level
// first parameter, which is correct for shape A).
std::string innermost_wrapper_callable_name(const DecoratorSchema& schema) {
    if (schema.innermost_wrapper != nullptr) {
        for (const AstValue& d : schema.innermost_wrapper->list("decorator_list")) {
            if (!d.is_node()) continue;
            const AstNode& dec = d.as_node();
            if (dec.kind() != "Call") continue;
            const AstNode* df = dec.child("func");
            if (df == nullptr || !is_name(*df, "wraps")) continue;
            const std::vector<AstValue>& args = dec.list("args");
            if (args.size() == 1 && args[0].is_node() && args[0].as_node().kind() == "Name") {
                std::string n = args[0].as_node().string_field("id").value_or("");
                if (!n.empty()) return n;
            }
        }
    }
    return schema.func_param;
}

std::optional<DecoratorSchema> validate_decorator_definition(
    const AstNode& template_def, bool wraps_imported, DiagnosticSink& diagnostics) {
    std::string deco_name = template_def.string_field("name").value_or("");
    const AstNode* args_node = template_def.child("args");
    if (args_node == nullptr) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "decorator '" + deco_name + "' has no parameter list", template_def.span());
        return std::nullopt;
    }

    // First positional-or-keyword parameter: `func` / `actual_func`.
    const std::vector<AstValue>& normal = args_node->list("args");
    if (!args_node->list("posonlyargs").empty() || normal.size() != 1 || !normal[0].is_node()) {
        diagnostics.emplace_back(
            Severity::Error, Stage::Resolve,
            "decorator '" + deco_name +
                "' must take exactly one 'Callable[P, R]' parameter as its first parameter "
                "(function-decorators.md §3)",
            template_def.span());
        return std::nullopt;
    }
    const AstNode& func_arg = normal[0].as_node();
    std::string func_param = func_arg.string_field("arg").value_or("");
    const AstNode* func_ann = func_arg.child("annotation");

    DecoratorSchema schema;
    schema.name = deco_name;
    schema.def = &template_def;
    schema.func_param = func_param;
    schema.span = template_def.span();

    // The `**P` / `R` type parameters must be declared on the template itself
    // (`def name[**P, R](...)`, function-decorators.md §3 rule 1 and §4) --
    // recovered from the `Callable[P, R]` annotation so the names are not
    // hardcoded, then verified against the PEP 695 `type_params` list.
    std::string pspec, typevar;
    {
        const AstNode* callable = func_ann;
        const AstNode* union_lhs = callable != nullptr ? union_none_lhs(*callable) : nullptr;
        if (union_lhs != nullptr) callable = union_lhs;  // `Callable[P, R] | None`
        const AstNode* maybe_nullable_ann = func_ann;
        if (callable != func_ann) maybe_nullable_ann = callable;
        if (callable == nullptr || callable->kind() != "Subscript" || !is_name(*callable->child("value"), "Callable")) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "decorator '" + deco_name + "' parameter '" + func_param +
                    "' must be annotated 'Callable[P, R]' (function-decorators.md §3)",
                func_arg.span());
            return std::nullopt;
        }
        const AstNode* slice = callable->child("slice");
        if (slice == nullptr || slice->kind() != "Tuple") {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                      "decorator '" + deco_name + "' parameter '" + func_param +
                                          "' must be annotated 'Callable[P, R]' (function-decorators.md §3)",
                                      func_arg.span());
            return std::nullopt;
        }
        const std::vector<AstValue>& elts = slice->list("elts");
        if (elts.size() != 2 || !elts[0].is_node() || !elts[1].is_node() ||
            elts[0].as_node().kind() != "Name" || elts[1].as_node().kind() != "Name") {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                      "decorator '" + deco_name + "' parameter '" + func_param +
                                          "' must be annotated 'Callable[P, R]' (function-decorators.md §3)",
                                      func_arg.span());
            return std::nullopt;
        }
        pspec = get_id(elts[0].as_node());
        typevar = get_id(elts[1].as_node());
        if (pspec.empty() || typevar.empty()) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                      "decorator '" + deco_name + "' parameter '" + func_param +
                                          "' must be annotated 'Callable[P, R]' (function-decorators.md §3)",
                                      func_arg.span());
            return std::nullopt;
        }
        // Verify the PEP 695 `type_params` list declares exactly these two,
        // with the right kinds (`**P` ParamSpec, `R` TypeVar).
        bool saw_pspec = false;
        bool saw_typevar = false;
        for (const AstValue& tp_value : template_def.list("type_params")) {
            if (!tp_value.is_node()) continue;
            const AstNode& tp = tp_value.as_node();
            std::string tp_name = tp.string_field("name").value_or("");
            if (tp.kind() == "ParamSpec" && tp_name == pspec) saw_pspec = true;
            if (tp.kind() == "TypeVar" && tp_name == typevar) saw_typevar = true;
        }
        if (!saw_pspec) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "decorator '" + deco_name + "' must declare its ParamSpec type parameter '" + pspec +
                    "' as 'def " + deco_name + "[**" + pspec + ", ...](...)' (PEP 695, function-decorators.md §4)",
                func_arg.span());
            return std::nullopt;
        }
        if (!saw_typevar) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "decorator '" + deco_name + "' must declare its TypeVar type parameter '" + typevar +
                    "' as 'def " + deco_name + "[..., " + typevar + "](...)' (PEP 695, function-decorators.md §4)",
                func_arg.span());
            return std::nullopt;
        }
        if (maybe_nullable_ann == func_ann) {
            schema.return_var = typevar;
            schema.has_wraps = true;
            // Shape A: `-> Callable[P, R]`.
            const AstNode* returns = template_def.child("returns");
            if (returns == nullptr || !is_callable_pspec(*returns, pspec, typevar)) {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Resolve,
                    "decorator '" + deco_name + "' must declare return type 'Callable[" + pspec + ", " + typevar +
                        "]' (function-decorators.md §3)",
                    template_def.span());
                return std::nullopt;
            }
        } else {
            schema.is_factory = true;
            schema.return_var = typevar;
            schema.has_wraps = true;
            // Shape B also declares `-> Callable[P, R]`.
            const AstNode* returns = template_def.child("returns");
            if (returns == nullptr || !is_callable_pspec(*returns, pspec, typevar)) {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Resolve,
                    "decorator factory '" + deco_name + "' must declare return type 'Callable[" + pspec + ", " +
                        typevar + "]' (function-decorators.md §3)",
                    template_def.span());
                return std::nullopt;
            }
        }
        // The custom args of shape B are the keyword-only parameters.
        for (const AstValue& kw_value : args_node->list("kwonlyargs")) {
            if (!kw_value.is_node()) continue;
            const AstNode& kw = kw_value.as_node();
            DecoratorCustomArg custom;
            custom.name = kw.string_field("arg").value_or("");
            custom.type_ann = kw.child("annotation");
            schema.custom_args.push_back(std::move(custom));
        }
        const std::vector<AstValue>& kw_defaults = args_node->list("kw_defaults");
        for (size_t i = 0; i < kw_defaults.size() && i < schema.custom_args.size(); ++i) {
            if (!kw_defaults[i].is_null()) {
                schema.custom_args[i].default_expr = kw_defaults[i].is_node() ? &kw_defaults[i].as_node() : nullptr;
            }
        }
        // Shape B: `func` must default to None.
        const std::vector<AstValue>& defaults = args_node->list("defaults");
        bool func_defaults_none = defaults.size() == 1 && defaults[0].is_node() &&
                                  is_none(&defaults[0].as_node());
        if (schema.is_factory && !func_defaults_none) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "decorator factory '" + deco_name + "' parameter '" + func_param +
                    "' must default to None ('func: Callable[" + pspec + ", " + typevar +
                    "] | None = None'; function-decorators.md §3)",
                func_arg.span());
            return std::nullopt;
        }
        if (!schema.is_factory && func_ann != maybe_nullable_ann) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "decorator '" + deco_name + "' parameter '" + func_param +
                    "' must be annotated 'Callable[" + pspec + ", " + typevar +
                    "]' -- the '| None' factory shape requires the factory body "
                    "(function-decorators.md §3)",
                func_arg.span());
            return std::nullopt;
        }
    }

    // Body shape (function-decorators.md §3 rules 1-2).
    const std::vector<AstValue>& body = template_def.list("body");
    if (body.empty() || !body[0].is_node()) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "decorator '" + deco_name + "' has an empty body", template_def.span());
        return std::nullopt;
    }
    const AstNode& inner = body[0].as_node();
    if (inner.kind() != "FunctionDef") {
        diagnostics.emplace_back(
            Severity::Error, Stage::Resolve,
            "decorator '" + deco_name +
                "' body must start with the nested 'def wrapper' (function-decorators.md §3)",
            inner.span());
        return std::nullopt;
    }
    schema.wrapper_param = inner.string_field("name").value_or("");

    if (!schema.is_factory) {
        // Shape A body: exactly [def wrapper, return wrapper].
        if (body.size() != 2 || !body[1].is_node() || body[1].as_node().kind() != "Return") {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "decorator '" + deco_name +
                    "' body must contain only the nested 'def wrapper' and 'return wrapper' "
                    "(function-decorators.md §3)",
                template_def.span());
            return std::nullopt;
        }
        const AstNode* ret_value = body[1].as_node().child("value");
        if (ret_value == nullptr || !is_name(*ret_value, schema.wrapper_param)) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "decorator '" + deco_name + "' must end with 'return " + schema.wrapper_param +
                    "' (function-decorators.md §3)",
                body[1].as_node().span());
            return std::nullopt;
        }
        std::optional<WrapperParamInfo> wrapper =
            validate_wrapper(inner, func_param, pspec, typevar, diagnostics);
        if (!wrapper.has_value()) return std::nullopt;
        schema.args_param = wrapper->args_name;
        schema.kwargs_param = wrapper->kwargs_name;
        schema.innermost_wrapper = &inner;
    } else {
        // Shape B body: exactly [def decorador, if func is not None: return
        // decorador(func), return decorador].
        if (body.size() != 3 || !body[1].is_node() || !body[2].is_node() ||
            body[1].as_node().kind() != "If" || body[2].as_node().kind() != "Return") {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "decorator factory '" + deco_name +
                    "' body must contain only the nested 'def decorador', the "
                    "'if " + func_param + " is not None: return " + schema.wrapper_param + "(" + func_param +
                    ")' guard, and 'return " + schema.wrapper_param + "' (function-decorators.md §3)",
                template_def.span());
            return std::nullopt;
        }
        const AstNode& if_node = body[1].as_node();
        const AstNode* test = if_node.child("test");
        const std::vector<AstValue>& if_body = if_node.list("body");
        if (test == nullptr || test->kind() != "Compare" || !if_body.empty() && if_body.size() == 1 &&
            if_body[0].is_node() && if_body[0].as_node().kind() == "Return") {
            // shape check falls through to the explicit checks below
        }
        {
            bool ok_test = test != nullptr && test->kind() == "Compare";
            if (ok_test) {
                const AstNode* left = test->child("left");
                const std::vector<AstValue>& ops = test->list("ops");
                const std::vector<AstValue>& comps = test->list("comparators");
                ok_test = left != nullptr && is_name(*left, func_param) && ops.size() == 1 && ops[0].is_node() &&
                          ops[0].as_node().kind() == "IsNot" &&
                          comps.size() == 1 && comps[0].is_node() && is_none(&comps[0].as_node());
            }
            bool ok_body = if_body.size() == 1 && if_body[0].is_node() &&
                           if_body[0].as_node().kind() == "Return";
            if (ok_body) {
                const AstNode* ret_value = if_body[0].as_node().child("value");
                ok_body = ret_value != nullptr && ret_value->kind() == "Call" &&
                          ret_value->child("func") != nullptr &&
                          is_name(*ret_value->child("func"), schema.wrapper_param);
                const std::vector<AstValue>& call_args = ret_value->list("args");
                ok_body = ok_body && call_args.size() == 1 && call_args[0].is_node() &&
                          is_name(call_args[0].as_node(), func_param);
            }
            if (!ok_test || !ok_body) {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Resolve,
                    "decorator factory '" + deco_name + "' must contain exactly the 'if " + func_param +
                        " is not None: return " + schema.wrapper_param + "(" + func_param +
                        ")' guard and 'return " + schema.wrapper_param + "' (function-decorators.md §3)",
                    if_node.span());
                return std::nullopt;
            }
        }
        const AstNode* final_return = body[2].as_node().child("value");
        if (final_return == nullptr || !is_name(*final_return, schema.wrapper_param)) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "decorator factory '" + deco_name + "' must end with 'return " + schema.wrapper_param +
                    "' (function-decorators.md §3)",
                body[2].as_node().span());
            return std::nullopt;
        }
        // The inner `decorador` is itself a shape-A-style decorator over
        // `actual_func`.
        std::string inner_func_param = func_param;
        std::string inner_pspec = pspec;
        std::string inner_typevar = typevar;
        // Recover `actual_func` from the decorador's own first parameter.
        const AstNode* inner_args = inner.child("args");
        std::optional<WrapperParamInfo> wrapper;
        if (inner_args != nullptr && inner_args->list("args").size() == 1 && inner_args->list("args")[0].is_node()) {
            inner_func_param = inner_args->list("args")[0].as_node().string_field("arg").value_or("");
        }
        // The decorador's body must itself be [def wrapper, return wrapper].
        const std::vector<AstValue>& inner_body = inner.list("body");
        if (inner_body.size() != 2 || !inner_body[0].is_node() || inner_body[0].as_node().kind() != "FunctionDef" ||
            !inner_body[1].is_node() || inner_body[1].as_node().kind() != "Return") {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "decorator factory '" + deco_name + "' inner decorator must contain only the nested "
                    "'def wrapper' and 'return wrapper' (function-decorators.md §3)",
                inner.span());
            return std::nullopt;
        }
        const AstNode* inner_ret_value = inner_body[1].as_node().child("value");
        std::string inner_wrapper_name = inner_body[0].as_node().string_field("name").value_or("");
        if (inner_ret_value == nullptr || !is_name(*inner_ret_value, inner_wrapper_name)) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "decorator factory '" + deco_name + "' inner decorator must end with 'return " +
                    inner_wrapper_name + "' (function-decorators.md §3)",
                inner_body[1].as_node().span());
            return std::nullopt;
        }
        wrapper = validate_wrapper(inner_body[0].as_node(), inner_func_param, inner_pspec, inner_typevar, diagnostics);
        if (!wrapper.has_value()) return std::nullopt;
        schema.args_param = wrapper->args_name;
        schema.kwargs_param = wrapper->kwargs_name;
        schema.innermost_wrapper = &inner_body[0].as_node();
    }

    // Collect the metadata the wrapper body reads off the callable parameter
    // (function-decorators.md §10). The innermost wrapper is where the reads
    // live; its body is what becomes the wrapper template's body. The
    // callable's name *inside the wrapper body* is the innermost wrapper's
    // own bound callable (`func` in shape A, `actual_func` in shape B) --
    // recovered from the mandatory `@wraps(<name>)` marker.
    if (schema.innermost_wrapper != nullptr) {
        std::string wrapper_func = innermost_wrapper_callable_name(schema);
        for (const AstValue& s : schema.innermost_wrapper->list("body")) {
            if (s.is_node()) collect_metadata_reads(s.as_node(), wrapper_func, schema.read_metadata);
        }
    }

    if (!wraps_imported) {
        diagnostics.emplace_back(
            Severity::Error, Stage::Resolve,
            "decorator '" + deco_name +
                "' uses '@wraps(...)' but 'from functools import wraps' is missing "
                "(function-decorators.md §10)",
            template_def.span());
        return std::nullopt;
    }

    return schema;
}

// True iff `decorator` (a decorator AST node) is the bare-name/call shape
// naming `name` -- same scope as outline.cpp's decorator_name_is.
bool decorator_is_bare_name(const AstNode& decorator, const std::string& name) {
    if (decorator.kind() == "Name") return get_id(decorator) == name;
    if (decorator.kind() == "Call") {
        const AstNode* func = decorator.child("func");
        return func != nullptr && func->kind() == "Name" && get_id(*func) == name;
    }
    return false;
}

bool module_imports_symbol(const natpy::frontend::ModuleOutline& outline, const std::string& module,
                           const std::string& symbol) {
    for (const natpy::frontend::ImportDecl& imp : outline.imports) {
        if (imp.kind != natpy::frontend::ImportKind::FromImport || imp.module != module) continue;
        for (const natpy::frontend::ImportedSymbol& s : imp.symbols) {
            if (s.name == symbol) return true;
        }
    }
    return false;
}

bool decorator_arg_is_constant(const AstNode* value) {
    if (value == nullptr) return true;  // a `None` keyword-arg default slot
    if (value->kind() == "Constant") {
        const AstValue* v = value->get("value");
        return v != nullptr && (v->is_bool() || v->is_int() || v->is_double() || v->is_string() || v->is_null());
    }
    if (value->kind() == "Name" && get_id(*value) == "None") return true;
    if (value->kind() == "UnaryOp") {
        const AstNode* op = value->child("op");
        const AstNode* operand = value->child("operand");
        if (op != nullptr && op->kind() == "USub" && operand != nullptr && operand->kind() == "Constant") {
            return true;
        }
    }
    return false;
}

const AstNode* effective_custom_arg_value(const DecoratorSchema& schema, const std::string& name,
                                          const std::vector<natpy::frontend::DecoratorArg>& app_args) {
    for (const natpy::frontend::DecoratorArg& a : app_args) {
        if (a.name.has_value() && *a.name == name) return a.value;
    }
    for (const DecoratorCustomArg& c : schema.custom_args) {
        if (c.name == name) return c.default_expr;
    }
    return nullptr;
}

}  // namespace natpy::sema