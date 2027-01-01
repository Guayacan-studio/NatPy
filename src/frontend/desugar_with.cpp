#include "desugar_with.h"

#include <utility>
#include <vector>

#include "ast_build.h"
#include "desugar_async.h"

namespace natpy::frontend {

namespace {

using natpy::diagnostics::SourceSpan;
using namespace ast_build;

// A bare `raise` (re-raise the currently-handled exception): no "exc"/
// "cause" fields at all -- checker.cpp's Raise handling (TypedNodeKind::
// Raise) treats a missing "exc" child as exactly this, matching a genuine
// parse of a bare `raise` statement.
AstNode make_bare_raise(const SourceSpan& span) { return AstNode("Raise", span); }

AstNode make_except_handler(const std::string& type_name, const std::string& bound_name,
                             std::vector<AstValue> body, const SourceSpan& span) {
    AstNode n("ExceptHandler", span);
    n.set_field("type", node_val(make_name(type_name, "Load", span)));
    n.set_field("name", AstValue(bound_name));
    n.set_field("body", AstValue(std::move(body)));
    return n;
}

AstNode make_try(std::vector<AstValue> body, std::vector<AstValue> handlers, std::vector<AstValue> finalbody,
                 const SourceSpan& span) {
    AstNode n("Try", span);
    n.set_field("body", AstValue(std::move(body)));
    n.set_field("handlers", AstValue(std::move(handlers)));
    n.set_field("finalbody", AstValue(std::move(finalbody)));
    return n;
}

// Recognizes exactly the desugared shape build_single_with() below
// produces, so checker.cpp can validate that the with-expression's static
// type declares both __enter__ and __exit__ (a real semantic requirement --
// see this file's header comment for why an *ordinary* undeclared-method
// call doesn't already produce a clean compile error the way one might
// expect: type_of_call's generic method-not-found path silently returns
// nullopt with no diagnostic today).
constexpr const char* kWithMarkerField = "__natpy_with_marker";
constexpr const char* kWithCmNameField = "__natpy_with_cm_name";
// Marks the handler's `if not __exit__(...)`: an `__exit__ -> None` never
// swallows, so the emitter calls it and re-raises unconditionally.
constexpr const char* kWithExitTestField = "__natpy_with_exit_test";

class Desugarer {
public:
    void run(AstNode& module_ast) { desugar_stmt_list(module_ast.field("body").as_list_mutable()); }

private:
    size_t counter_ = 0;
    bool is_async_ = false;  // the statement being rewritten is an `async with`

    // `cm.__enter__(args)`, or `await cm.__aenter__(args)`; `name` is "enter" or "exit".
    AstNode protocol_call(const std::string& cm, const std::string& name, std::vector<AstValue> args, const SourceSpan& span) const {
        const std::string method = (is_async_ ? "__a" : "__") + name + "__";
        AstNode call = make_call(node_val(make_attribute(node_val(make_name(cm, "Load", span)), method, "Load", span)),
                                 std::move(args), span);
        if (!is_async_) return call;
        AstNode await("Await", span);
        await.set_field("value", node_val(std::move(call)));
        return await;
    }

    std::string fresh(const std::string& prefix) { return prefix + std::to_string(counter_++); }

    // Walks `stmts` in place, replacing every With element with its desugared
    // sibling-statement sequence, and recursing into the statement lists of
    // every statement.
    void desugar_stmt_list(std::vector<AstValue>& stmts) {
        std::vector<AstValue> out;
        for (AstValue& value : stmts) {
            AstNode& stmt = value.as_node_mutable();
            for (auto& [name, field] : stmt.fields_mutable()) {
                if (name == "body" || name == "orelse" || name == "finalbody" || name == "handlers" ||
                    name == "cases") {
                    desugar_stmt_list(field.as_list_mutable());
                }
            }
            if (stmt.kind() != "With") {
                out.push_back(std::move(value));
                continue;
            }
            const SourceSpan span = stmt.span();
            is_async_ = stmt.int_field(kIsAsyncField).value_or(0) != 0;
            for (AstValue& replacement : build_with_chain(stmt.field("items").as_list_mutable(), 0,
                                                          std::move(stmt.field("body").as_list_mutable()), span)) {
                out.push_back(std::move(replacement));
            }
        }
        stmts = std::move(out);
    }

    // `with a, b: BODY` desugars to `with a: with b: BODY` (nested),
    // matching CPython's own definition (dunder-methods.md §9) --
    // implemented by recursing from the last withitem inward, each level
    // wrapping the previous level's whole statement sequence as its body.
    std::vector<AstValue> build_with_chain(std::vector<AstValue>& items, size_t idx, std::vector<AstValue> body,
                                            const SourceSpan& span) {
        if (idx >= items.size()) return body;
        AstNode& item = items[idx].as_node_mutable();
        std::vector<AstValue> inner_body = build_with_chain(items, idx + 1, std::move(body), span);
        return build_single_with(std::move(item.field("context_expr")), std::move(item.field("optional_vars")),
                                 std::move(inner_body), span);
    }

    // `with EXPR as NAME: BODY` (single context manager) becomes PEP 343's shape:
    //
    //   __with_cm_N = EXPR
    //   NAME = __with_cm_N.__enter__()        # or a bare Expr call, no `as`
    //   __with_hit_N = False
    //   try:
    //       BODY
    //   except BaseException as __with_exc_N:
    //       __with_hit_N = True
    //       if not __with_cm_N.__exit__(type(__with_exc_N), __with_exc_N, None):
    //           raise
    //   finally:
    //       if not __with_hit_N:
    //           __with_cm_N.__exit__(None, None, None)
    //   del __with_cm_N
    //
    // EXPR and `__enter__()` sit outside the try: a manager that was never
    // entered is never exited. The `finally` is what runs `__exit__` when BODY
    // leaves through `return`/`break`/`continue`; `__with_hit_N` keeps it from
    // running a second time after the exceptional path already did.
    std::vector<AstValue> build_single_with(AstValue context_expr, AstValue optional_vars, std::vector<AstValue> body,
                                             const SourceSpan& span) {
        std::string cm = fresh("__with_cm_");
        std::string hit = fresh("__with_hit_");
        std::string exc = fresh("__with_exc_");

        std::vector<AstValue> out;

        // __with_cm_N = EXPR
        out.push_back(
            node_val(make_assign(node_val(make_name(cm, "Store", span)), std::move(context_expr), span)));

        // NAME = __with_cm_N.__enter__()  /  __with_cm_N.__enter__()
        AstNode enter_call = protocol_call(cm, "enter", {}, span);
        if (optional_vars.is_node()) {
            out.push_back(node_val(make_assign(std::move(optional_vars), node_val(std::move(enter_call)), span)));
        } else {
            out.push_back(node_val(make_expr_stmt(node_val(std::move(enter_call)), span)));
        }

        // __with_hit_N = False
        out.push_back(node_val(make_assign(node_val(make_name(hit, "Store", span)),
                                            node_val(make_constant(AstValue(false), span)), span)));

        // except BaseException as __with_exc_N:
        //     if not __with_cm_N.__exit__(type(__with_exc_N), __with_exc_N, None):
        //         raise
        std::vector<AstValue> exit_exc_args;
        std::vector<AstValue> type_call_args;
        type_call_args.push_back(node_val(make_name(exc, "Load", span)));
        exit_exc_args.push_back(
            node_val(make_call(node_val(make_name("type", "Load", span)), std::move(type_call_args), span)));
        exit_exc_args.push_back(node_val(make_name(exc, "Load", span)));
        exit_exc_args.push_back(node_val(make_constant(AstValue(), span)));
        AstNode exit_exc_call = protocol_call(cm, "exit", std::move(exit_exc_args), span);
        std::vector<AstValue> raise_body;
        raise_body.push_back(node_val(make_bare_raise(span)));
        AstNode if_not_exit =
            make_if(node_val(make_unary("Not", node_val(std::move(exit_exc_call)), span)), std::move(raise_body), {},
                    span);
        if_not_exit.set_field(kWithExitTestField, AstValue(true));
        std::vector<AstValue> handler_body;
        handler_body.push_back(node_val(make_assign(node_val(make_name(hit, "Store", span)),
                                                    node_val(make_constant(AstValue(true), span)), span)));
        handler_body.push_back(node_val(std::move(if_not_exit)));
        std::vector<AstValue> handlers;
        // `BaseException`: in a generator this also sees the generator being closed, so `__exit__` receives the
        // GeneratorExit as in CPython (control-flow.md §3a); everywhere else it is `Exception`.
        handlers.push_back(node_val(make_except_handler("BaseException", exc, std::move(handler_body), span)));

        // finally: if not __with_hit_N: __with_cm_N.__exit__(None, None, None)
        std::vector<AstValue> exit_clean_args;
        exit_clean_args.push_back(node_val(make_constant(AstValue(), span)));
        exit_clean_args.push_back(node_val(make_constant(AstValue(), span)));
        exit_clean_args.push_back(node_val(make_constant(AstValue(), span)));
        AstNode exit_clean_call = protocol_call(cm, "exit", std::move(exit_clean_args), span);
        std::vector<AstValue> clean_if_body;
        clean_if_body.push_back(node_val(make_expr_stmt(node_val(std::move(exit_clean_call)), span)));
        std::vector<AstValue> finalbody;
        finalbody.push_back(node_val(make_if(node_val(make_unary("Not", node_val(make_name(hit, "Load", span)), span)),
                                             std::move(clean_if_body), {}, span)));

        AstNode try_node = make_try(std::move(body), std::move(handlers), std::move(finalbody), span);
        try_node.set_field(kWithMarkerField, AstValue(true));
        if (is_async_) try_node.set_field(kIsAsyncField, AstValue(int64_t{1}));
        try_node.set_field(kWithCmNameField, AstValue(cm));
        out.push_back(node_val(std::move(try_node)));

        // del __with_cm_N
        AstNode release("Delete", span);
        std::vector<AstValue> released;
        released.push_back(node_val(make_name(cm, "Del", span)));
        release.set_field("targets", AstValue(std::move(released)));
        out.push_back(node_val(std::move(release)));

        return out;
    }
};

}  // namespace

void desugar_with_statements(AstNode& module_ast) {
    Desugarer desugarer;
    desugarer.run(module_ast);
}

}  // namespace natpy::frontend
