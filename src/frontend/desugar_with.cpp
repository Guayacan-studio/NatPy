#include "desugar_with.h"

#include <utility>
#include <vector>

namespace natpy::frontend {

namespace {

using natpy::diagnostics::SourceSpan;

AstValue node_val(AstNode n) { return AstValue(std::make_unique<AstNode>(std::move(n))); }

// A "singleton" AST node -- one that carries no fields of its own, just a
// `kind` string (e.g. expr_context's Load/Store/Del, unaryop's Not).
// Mirrors parser_native.cpp's write_singleton, which every real parse of
// these node shapes goes through.
AstNode make_singleton(const std::string& kind, const SourceSpan& span) { return AstNode(kind, span); }

AstNode make_name(const std::string& id, const std::string& ctx_kind, const SourceSpan& span) {
    AstNode n("Name", span);
    n.set_field("id", AstValue(id));
    n.set_field("ctx", node_val(make_singleton(ctx_kind, span)));
    return n;
}

AstNode make_attribute(AstValue value, const std::string& attr, const std::string& ctx_kind, const SourceSpan& span) {
    AstNode n("Attribute", span);
    n.set_field("value", std::move(value));
    n.set_field("attr", AstValue(attr));
    n.set_field("ctx", node_val(make_singleton(ctx_kind, span)));
    return n;
}

AstNode make_call(AstValue func, std::vector<AstValue> args, const SourceSpan& span) {
    AstNode n("Call", span);
    n.set_field("func", std::move(func));
    n.set_field("args", AstValue(std::move(args)));
    n.set_field("keywords", AstValue(std::vector<AstValue>{}));
    return n;
}

AstNode make_constant_none(const SourceSpan& span) {
    AstNode n("Constant", span);
    n.set_field("value", AstValue());  // null == None, per is_none_literal's own convention
    n.set_field("kind", AstValue());
    return n;
}

AstNode make_constant_bool(bool value, const SourceSpan& span) {
    AstNode n("Constant", span);
    n.set_field("value", AstValue(value));
    n.set_field("kind", AstValue());
    return n;
}

AstNode make_assign(AstValue target, AstValue value, const SourceSpan& span) {
    AstNode n("Assign", span);
    std::vector<AstValue> targets;
    targets.push_back(std::move(target));
    n.set_field("targets", AstValue(std::move(targets)));
    n.set_field("value", std::move(value));
    n.set_field("type_comment", AstValue());
    return n;
}

AstNode make_expr_stmt(AstValue value, const SourceSpan& span) {
    AstNode n("Expr", span);
    n.set_field("value", std::move(value));
    return n;
}

AstNode make_unary_not(AstValue operand, const SourceSpan& span) {
    AstNode n("UnaryOp", span);
    n.set_field("op", node_val(make_singleton("Not", span)));
    n.set_field("operand", std::move(operand));
    return n;
}

AstNode make_if(AstValue test, std::vector<AstValue> body, std::vector<AstValue> orelse, const SourceSpan& span) {
    AstNode n("If", span);
    n.set_field("test", std::move(test));
    n.set_field("body", AstValue(std::move(body)));
    n.set_field("orelse", AstValue(std::move(orelse)));
    return n;
}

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
    void run(AstNode& module_ast) {
        if (AstValue* body = module_ast.get_mutable("body"); body != nullptr && body->is_list()) {
            desugar_stmt_list(body->as_list_mutable());
        }
    }

private:
    size_t counter_ = 0;

    std::string fresh(const std::string& prefix) { return prefix + std::to_string(counter_++); }

    // Recurses into every statement-list-bearing field of `stmt` (a
    // statement that is NOT itself a With/AsyncWith -- those are handled,
    // and their body already recursed into, by desugar_stmt_list directly).
    void recurse_into_nested_lists(AstNode& stmt) {
        const std::string& k = stmt.kind();
        auto recurse_field = [&](const char* field) {
            if (AstValue* v = stmt.get_mutable(field); v != nullptr && v->is_list()) {
                desugar_stmt_list(v->as_list_mutable());
            }
        };
        if (k == "If") {
            recurse_field("body");
            recurse_field("orelse");
        } else if (k == "For" || k == "AsyncFor" || k == "While") {
            recurse_field("body");
            recurse_field("orelse");
        } else if (k == "Try" || k == "TryStar") {
            recurse_field("body");
            recurse_field("orelse");
            recurse_field("finalbody");
            if (AstValue* handlers = stmt.get_mutable("handlers"); handlers != nullptr && handlers->is_list()) {
                for (AstValue& hv : handlers->as_list_mutable()) {
                    if (!hv.is_node()) continue;
                    AstNode& handler = hv.as_node_mutable();
                    if (AstValue* hb = handler.get_mutable("body"); hb != nullptr && hb->is_list()) {
                        desugar_stmt_list(hb->as_list_mutable());
                    }
                }
            }
        } else if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "ClassDef") {
            recurse_field("body");
        }
        // Every other statement kind (Assign, Return, Expr, Raise, ...) has
        // no nested statement-list field, so there is nothing further to
        // walk -- any With/AsyncWith it might syntactically contain (it
        // can't; With only nests inside statement lists) doesn't apply.
    }

    // Walks `stmts` in place, replacing every With/AsyncWith element with
    // its desugared sibling-statement sequence (splicing 1 element out, N
    // elements in), and recursing into every other statement's own nested
    // statement lists.
    void desugar_stmt_list(std::vector<AstValue>& stmts) {
        for (size_t i = 0; i < stmts.size();) {
            if (!stmts[i].is_node()) {
                ++i;
                continue;
            }
            AstNode& stmt = stmts[i].as_node_mutable();
            if (stmt.kind() == "With" || stmt.kind() == "AsyncWith") {
                SourceSpan span = stmt.span();
                std::vector<AstValue> body;
                if (AstValue* b = stmt.get_mutable("body"); b != nullptr && b->is_list()) {
                    desugar_stmt_list(b->as_list_mutable());  // nested `with`s inside the body first
                    body = std::move(b->as_list_mutable());
                }
                std::vector<AstValue> items;
                if (AstValue* it = stmt.get_mutable("items"); it != nullptr && it->is_list()) {
                    items = std::move(it->as_list_mutable());
                }
                std::vector<AstValue> replacement = build_with_chain(items, 0, std::move(body), span);
                stmts.erase(stmts.begin() + static_cast<std::ptrdiff_t>(i));
                stmts.insert(stmts.begin() + static_cast<std::ptrdiff_t>(i),
                              std::make_move_iterator(replacement.begin()),
                              std::make_move_iterator(replacement.end()));
                i += replacement.size();
            } else {
                recurse_into_nested_lists(stmt);
                ++i;
            }
        }
    }

    // `with a, b: BODY` desugars to `with a: with b: BODY` (nested),
    // matching CPython's own definition (dunder-methods.md §9) --
    // implemented by recursing from the last withitem inward, each level
    // wrapping the previous level's whole statement sequence as its body.
    std::vector<AstValue> build_with_chain(std::vector<AstValue>& items, size_t idx, std::vector<AstValue> body,
                                            const SourceSpan& span) {
        if (idx >= items.size()) return body;
        if (!items[idx].is_node()) return build_with_chain(items, idx + 1, std::move(body), span);
        AstNode& item = items[idx].as_node_mutable();
        AstValue context_expr;
        if (AstValue* ce = item.get_mutable("context_expr"); ce != nullptr) context_expr = std::move(*ce);
        AstValue optional_vars;
        if (AstValue* ov = item.get_mutable("optional_vars"); ov != nullptr) optional_vars = std::move(*ov);

        std::vector<AstValue> inner_body = build_with_chain(items, idx + 1, std::move(body), span);
        return build_single_with(std::move(context_expr), std::move(optional_vars), std::move(inner_body), span);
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
        AstNode enter_call =
            make_call(node_val(make_attribute(node_val(make_name(cm, "Load", span)), "__enter__", "Load", span)),
                      {}, span);
        if (optional_vars.is_node()) {
            out.push_back(node_val(make_assign(std::move(optional_vars), node_val(std::move(enter_call)), span)));
        } else {
            out.push_back(node_val(make_expr_stmt(node_val(std::move(enter_call)), span)));
        }

        // __with_hit_N = False
        out.push_back(node_val(make_assign(node_val(make_name(hit, "Store", span)),
                                            node_val(make_constant_bool(false, span)), span)));

        // except BaseException as __with_exc_N:
        //     if not __with_cm_N.__exit__(type(__with_exc_N), __with_exc_N, None):
        //         raise
        std::vector<AstValue> exit_exc_args;
        std::vector<AstValue> type_call_args;
        type_call_args.push_back(node_val(make_name(exc, "Load", span)));
        exit_exc_args.push_back(
            node_val(make_call(node_val(make_name("type", "Load", span)), std::move(type_call_args), span)));
        exit_exc_args.push_back(node_val(make_name(exc, "Load", span)));
        exit_exc_args.push_back(node_val(make_constant_none(span)));
        AstNode exit_exc_call =
            make_call(node_val(make_attribute(node_val(make_name(cm, "Load", span)), "__exit__", "Load", span)),
                      std::move(exit_exc_args), span);
        std::vector<AstValue> raise_body;
        raise_body.push_back(node_val(make_bare_raise(span)));
        AstNode if_not_exit =
            make_if(node_val(make_unary_not(node_val(std::move(exit_exc_call)), span)), std::move(raise_body), {},
                    span);
        if_not_exit.set_field(kWithExitTestField, AstValue(true));
        std::vector<AstValue> handler_body;
        handler_body.push_back(node_val(make_assign(node_val(make_name(hit, "Store", span)),
                                                    node_val(make_constant_bool(true, span)), span)));
        handler_body.push_back(node_val(std::move(if_not_exit)));
        std::vector<AstValue> handlers;
        // `BaseException`: in a generator this also sees the generator being closed, so `__exit__` receives the
        // GeneratorExit as in CPython (control-flow.md §3a); everywhere else it is `Exception`.
        handlers.push_back(node_val(make_except_handler("BaseException", exc, std::move(handler_body), span)));

        // finally: if not __with_hit_N: __with_cm_N.__exit__(None, None, None)
        std::vector<AstValue> exit_clean_args;
        exit_clean_args.push_back(node_val(make_constant_none(span)));
        exit_clean_args.push_back(node_val(make_constant_none(span)));
        exit_clean_args.push_back(node_val(make_constant_none(span)));
        AstNode exit_clean_call =
            make_call(node_val(make_attribute(node_val(make_name(cm, "Load", span)), "__exit__", "Load", span)),
                      std::move(exit_clean_args), span);
        std::vector<AstValue> clean_if_body;
        clean_if_body.push_back(node_val(make_expr_stmt(node_val(std::move(exit_clean_call)), span)));
        std::vector<AstValue> finalbody;
        finalbody.push_back(node_val(make_if(node_val(make_unary_not(node_val(make_name(hit, "Load", span)), span)),
                                             std::move(clean_if_body), {}, span)));

        AstNode try_node = make_try(std::move(body), std::move(handlers), std::move(finalbody), span);
        try_node.set_field(kWithMarkerField, AstValue(true));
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
