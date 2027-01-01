#include "decorators.h"

#include "../frontend/desugar_async.h"

#include <tuple>
#include <utility>

namespace natpy::sema {

using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;
using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::frontend::is_none_literal;

namespace {

bool is_name(const AstNode& node, const std::string& name) {
    return node.kind() == "Name" && node.string_field("id") == name;
}

// The two names of a `Callable[P, R]` annotation, or nullopt for any other annotation and for none.
std::optional<std::pair<std::string, std::string>> callable_signature(const AstNode* annotation) {
    if (annotation == nullptr || annotation->kind() != "Subscript") return std::nullopt;
    const AstNode& slice = annotation->node("slice");
    if (!is_name(annotation->node("value"), "Callable") || slice.kind() != "Tuple") return std::nullopt;
    const std::vector<AstValue>& elts = slice.list("elts");
    if (elts.size() != 2) return std::nullopt;
    const AstNode& pspec = elts[0].as_node();
    const AstNode& typevar = elts[1].as_node();
    if (pspec.kind() != "Name" || typevar.kind() != "Name") return std::nullopt;
    return std::make_pair(*pspec.string_field("id"), *typevar.string_field("id"));
}

// `X` of an `X | None` annotation, or null.
const AstNode* optional_operand(const AstNode* annotation) {
    if (annotation == nullptr || annotation->kind() != "BinOp") return nullptr;
    if (annotation->node("op").kind() != "BitOr" || !is_none_literal(annotation->node("right"))) return nullptr;
    return &annotation->node("left");
}

bool is_pspec_attr(const AstNode* annotation, const std::string& pspec, const std::string& attr) {
    return annotation != nullptr && annotation->kind() == "Attribute" && is_name(annotation->node("value"), pspec) &&
           annotation->string_field("attr") == attr;
}

bool returns_name(const AstNode& return_stmt, const std::string& name) {
    const AstNode* value = return_stmt.child("value");
    return value != nullptr && is_name(*value, name);
}

// `s` returns without a value, a nested function's own `return` aside.
bool has_bare_return(const AstNode& s) {
    if (s.kind() == "Return") return s.child("value") == nullptr;
    return s.kind() != "FunctionDef" && any_child(s, has_bare_return);
}

// A call's or a decorator's only positional argument is `name`.
bool takes_only(const AstNode& call, const std::string& name) {
    const std::vector<AstValue>& args = call.list("args");
    return args.size() == 1 && is_name(args[0].as_node(), name);
}

// `if <func> is not None: return <decorate>(<func>)`, and in an `else` nothing but the return that follows it.
bool is_factory_guard(const AstNode& stmt, const std::string& func, const std::string& decorate) {
    const std::vector<AstValue>& orelse = stmt.list("orelse");
    if (stmt.list("body").size() != 1 || orelse.size() > 1) return false;
    if (!orelse.empty() && !(orelse[0].as_node().kind() == "Return" && returns_name(orelse[0].as_node(), decorate))) return false;
    const AstNode& test = stmt.node("test");
    if (test.kind() != "Compare" || !is_name(test.node("left"), func) || test.list("ops").size() != 1) return false;
    if (test.list("ops")[0].as_node().kind() != "IsNot") return false;
    if (!is_none_literal(test.list("comparators")[0].as_node())) return false;
    const AstNode& applied = stmt.list("body")[0].as_node();
    if (applied.kind() != "Return") return false;
    const AstNode* call = applied.child("value");
    return call != nullptr && call->kind() == "Call" && is_name(call->node("func"), decorate) && takes_only(*call, func) &&
           call->list("keywords").empty();
}

const std::set<std::string> kMetadataAttrs = {"__name__", "__qualname__", "__module__", "__doc__"};

// Collects the `func_param.<metadata>` reads anywhere below `node` into `out` (function-decorators.md §10).
void collect_metadata_reads(const AstNode& node, const std::string& func_param, std::set<std::string>& out) {
    if (node.kind() == "Attribute" && is_name(node.node("value"), func_param)) {
        std::string attr = *node.string_field("attr");
        if (kMetadataAttrs.count(attr) != 0) out.insert(attr);
    }
    for_each_child(node, [&](const AstNode& c) { collect_metadata_reads(c, func_param, out); });
}

// Checks one decorator definition against function-decorators.md §3 and fills `schema_`; the first violation is the
// one reported.
class DefinitionValidator {
public:
    DefinitionValidator(const AstNode& def, DiagnosticSink& diagnostics) : def_(def), diagnostics_(diagnostics) {}

    std::optional<DecoratorSchema> run() {
        schema_.name = *def_.string_field("name");
        schema_.def = &def_;
        schema_.span = def_.span();
        schema_.has_wraps = true;
        const AstNode* func = sole_parameter(def_, "decorator '" + schema_.name + "'");
        if (func == nullptr) return std::nullopt;
        const AstNode* factory_annotation = optional_operand(func->child("annotation"));
        schema_.is_factory = factory_annotation != nullptr;
        const std::string owner = (schema_.is_factory ? "decorator factory '" : "decorator '") + schema_.name + "'";
        if (!check_signature(owner, *func, schema_.is_factory ? factory_annotation : func->child("annotation")) ||
            !check_type_params(*func)) {
            return std::nullopt;
        }
        collect_custom_args();
        if (!(schema_.is_factory ? check_factory(owner, *func) : check_decorator(def_, owner, *func))) return std::nullopt;
        return schema_;
    }

private:
    bool fail(const SourceSpan& span, const std::string& message, const char* section = "3") {
        diagnostics_.emplace_back(Severity::Error, Stage::Resolve,
                                  message + " (function-decorators.md §" + section + ")", span);
        return false;
    }

    // The callable's parameter, the only one a decorated function is passed to.
    const AstNode* sole_parameter(const AstNode& def, const std::string& owner) {
        const AstNode& args = def.node("args");
        if (args.list("posonlyargs").empty() && args.list("args").size() == 1) {
            return &args.list("args")[0].as_node();
        }
        fail(def.span(), owner + " must take exactly one 'Callable[P, R]' parameter as its first parameter");
        return nullptr;
    }

    // `Callable[P, Awaitable[R]]`, of a decorator for `async def` alone.
    static bool gives_awaitable(const AstNode* annotation) {
        if (annotation == nullptr || annotation->kind() != "Subscript") return false;
        const AstNode& slice = annotation->node("slice");
        if (slice.kind() != "Tuple" || slice.list("elts").size() != 2) return false;
        const AstNode& result = slice.list("elts")[1].as_node();
        if (result.kind() != "Subscript") return false;
        std::string name = result.node("value").string_field("id").value_or("");  // `Awaitable`, or dotted
        name.erase(0, name.rfind('.') + 1);
        return name == "Awaitable" || name == "Coroutine";
    }

    // `func: Callable[P, R]` and `-> Callable[P, R]`, which name `P` and `R` for the rest.
    bool check_signature(const std::string& owner, const AstNode& func, const AstNode* annotation) {
        const auto signature = callable_signature(annotation);
        if (!signature.has_value()) {
            if (gives_awaitable(annotation)) {
                return fail(func.span(), owner + " awaits what it decorates, which is not supported: annotate 'Callable[P, R]' and "
                                                 "return the coroutine from the wrapper, or call a function that awaits it");
            }
            return fail(func.span(), owner + " parameter '" + *func.string_field("arg") + "' must be annotated 'Callable[P, R]'");
        }
        std::tie(pspec_, schema_.return_var) = *signature;
        if (callable_signature(def_.child("returns")) != signature) {
            return fail(def_.span(),
                        owner + " must declare return type 'Callable[" + pspec_ + ", " + schema_.return_var + "]'");
        }
        return true;
    }

    // The keyword-only parameters, which the wrapper's body reads as constants of the application.
    void collect_custom_args() {
        const AstNode& args = def_.node("args");
        const std::vector<AstValue>& defaults = args.list("kw_defaults");  // one per keyword-only parameter
        for (const AstNode& kw : args.nodes("kwonlyargs")) {
            const AstValue& value = defaults[schema_.custom_args.size()];
            schema_.custom_args.push_back(
                {*kw.string_field("arg"), kw.child("annotation"), value.is_node() ? &value.as_node() : nullptr});
        }
    }

    // `def name[**P, R]` (PEP 695).
    bool check_type_params(const AstNode& func) {
        std::set<std::pair<std::string, std::string>> declared;
        for (const AstNode& tp : def_.nodes("type_params")) declared.emplace(tp.kind(), *tp.string_field("name"));
        const std::string must = "decorator '" + schema_.name + "' must declare its ";
        if (declared.count({"ParamSpec", pspec_}) == 0) {
            return fail(func.span(), must + "ParamSpec type parameter '" + pspec_ + "' as 'def " + schema_.name + "[**" +
                                         pspec_ + ", ...](...)' (PEP 695)", "4");
        }
        if (declared.count({"TypeVar", schema_.return_var}) == 0) {
            return fail(func.span(), must + "TypeVar type parameter '" + schema_.return_var + "' as 'def " + schema_.name +
                                         "[..., " + schema_.return_var + "](...)' (PEP 695)", "4");
        }
        return true;
    }

    // Shape A, and the decorator nested in shape B: `def wrapper` and `return wrapper`.
    bool check_decorator(const AstNode& def, const std::string& owner, const AstNode& func) {
        const std::vector<AstValue>& body = def.list("body");
        if (body.size() != 2 || body[0].as_node().kind() != "FunctionDef" || body[1].as_node().kind() != "Return") {
            return fail(def.span(), owner + " body must contain only the nested 'def wrapper' and 'return wrapper'");
        }
        const AstNode& wrapper = body[0].as_node();
        const std::string name = *wrapper.string_field("name");
        if (!returns_name(body[1].as_node(), name)) {
            return fail(body[1].as_node().span(), owner + " must end with 'return " + name + "'");
        }
        if (!schema_.is_factory) schema_.wrapper_param = name;
        schema_.func_param = *func.string_field("arg");
        schema_.innermost_wrapper = &wrapper;
        return check_wrapper(wrapper);
    }

    // `@wraps(func) def wrapper(*args: P.args, **kwargs: P.kwargs) -> R` (rules 5 and 6).
    bool check_wrapper(const AstNode& wrapper) {
        const std::string shown = "decorator wrapper '" + *wrapper.string_field("name") + "'";
        if (natpy::frontend::is_async_def(wrapper)) {
            return fail(wrapper.span(), shown + " cannot be an 'async def': return the coroutine the function gives");
        }
        // Only `functools.wraps` may stand on a nested def (canonical_markers.cpp).
        bool has_wraps = false;
        for (const AstNode& d : wrapper.nodes("decorator_list")) {
            if (d.kind() == "Call" && takes_only(d, schema_.func_param)) has_wraps = true;
        }
        if (!has_wraps) {
            return fail(wrapper.span(), shown + " is missing the mandatory '@wraps(" + schema_.func_param + ")' decorator");
        }
        const AstNode& args = wrapper.node("args");
        const AstNode* vararg = args.child("vararg");
        const AstNode* kwarg = args.child("kwarg");
        const bool forwards = args.list("posonlyargs").empty() && args.list("args").empty() &&
                              args.list("kwonlyargs").empty() && vararg != nullptr && kwarg != nullptr &&
                              is_pspec_attr(vararg->child("annotation"), pspec_, "args") &&
                              is_pspec_attr(kwarg->child("annotation"), pspec_, "kwargs");
        if (!forwards) {
            return fail(wrapper.span(), shown + " must declare exactly '*args: " + pspec_ +
                                            ".args' and '**kwargs: " + pspec_ + ".kwargs' and nothing else");
        }
        const AstNode* returns = wrapper.child("returns");
        if (returns == nullptr || !is_name(*returns, schema_.return_var)) {
            return fail(wrapper.span(), shown + " must declare return type '" + schema_.return_var +
                                            "', the decorator's TypeVar");
        }
        schema_.args_param = *vararg->string_field("arg");
        schema_.kwargs_param = *kwarg->string_field("arg");
        for (const AstNode& s : wrapper.nodes("body")) {
            collect_metadata_reads(s, schema_.func_param, schema_.read_metadata);
            schema_.bare_return |= has_bare_return(s);
        }
        return true;
    }

    // Shape B: `def decorate`, the guard and `return decorate`.
    bool check_factory(const std::string& owner, const AstNode& func) {
        const AstNode& args = def_.node("args");
        const std::string func_param = *func.string_field("arg");
        const std::vector<AstValue>& defaults = args.list("defaults");
        if (defaults.empty() || !is_none_literal(defaults[0].as_node())) {
            return fail(func.span(), owner + " parameter '" + func_param + "' must default to None ('func: Callable[" +
                                         pspec_ + ", " + schema_.return_var + "] | None = None')");
        }
        const std::vector<AstValue>& body = def_.list("body");
        const AstNode& decorate = body[0].as_node();
        const std::string name = decorate.string_field("name").value_or("decorate");
        const std::string guard = "'if " + func_param + " is not None: return " + name + "(" + func_param + ")' guard";
        if (body.size() != 3 || decorate.kind() != "FunctionDef" || body[1].as_node().kind() != "If" ||
            body[2].as_node().kind() != "Return") {
            return fail(def_.span(), owner + " body must contain only the nested 'def " + name + "', the " + guard +
                                         ", and 'return " + name + "'");
        }
        if (!is_factory_guard(body[1].as_node(), func_param, name)) {
            return fail(body[1].as_node().span(),
                        owner + " must contain exactly the " + guard + " and 'return " + name + "'");
        }
        if (!returns_name(body[2].as_node(), name)) {
            return fail(body[2].as_node().span(), owner + " must end with 'return " + name + "'");
        }
        schema_.wrapper_param = name;
        const std::string inner = owner + " inner decorator";
        const AstNode* inner_func = sole_parameter(decorate, inner);
        return inner_func != nullptr && check_decorator(decorate, inner, *inner_func);
    }

    const AstNode& def_;
    DiagnosticSink& diagnostics_;
    DecoratorSchema schema_;
    std::string pspec_;
};

}  // namespace

std::optional<DecoratorSchema> validate_decorator_definition(const AstNode& template_def, DiagnosticSink& diagnostics) {
    return DefinitionValidator(template_def, diagnostics).run();
}

bool decorator_arg_is_constant(const AstNode& value) {
    const bool negated = value.kind() == "UnaryOp" && value.node("op").kind() == "USub";
    const AstNode& literal = negated ? value.node("operand") : value;
    if (literal.kind() != "Constant") return false;
    const AstValue& v = *literal.get("value");
    return v.is_int() || v.is_double() || v.is_bool() || (!negated && !v.is_bytes());
}

const AstNode* effective_custom_arg_value(const DecoratorCustomArg& custom,
                                          const std::vector<natpy::frontend::DecoratorArg>& app_args) {
    for (const natpy::frontend::DecoratorArg& a : app_args) {
        if (a.name == custom.name) return a.value;
    }
    return custom.default_expr;
}

}  // namespace natpy::sema
