#include "desugar_yield_from.h"

#include <utility>
#include <vector>

namespace natpy::frontend {

namespace {

using natpy::diagnostics::SourceSpan;

AstValue node_val(AstNode n) { return AstValue(std::make_unique<AstNode>(std::move(n))); }

AstNode make_name(const std::string& id, const char* ctx_kind, const SourceSpan& span) {
    AstNode n("Name", span);
    n.set_field("id", AstValue(id));
    n.set_field("ctx", node_val(AstNode(ctx_kind, span)));
    return n;
}

// True iff `stmt` is exactly `Expr(value=YieldFrom(...))`.
bool is_yield_from_stmt(const AstNode& stmt) {
    if (stmt.kind() != "Expr") return false;
    const AstNode& v = stmt.node("value");
    return v.kind() == "YieldFrom";
}

class Desugarer {
public:
    void walk(AstNode& node) {
        for_each_child_value(node, [&](AstValue& child, const std::string&) {
            if (is_yield_from_stmt(child.as_node())) {
                child = node_val(build_loop(child.as_node_mutable()));
            } else {
                walk(child.as_node_mutable());
            }
        });
    }

private:
    size_t counter_ = 0;

    AstNode build_loop(AstNode& stmt) {
        SourceSpan span = stmt.span();
        AstValue iterable = std::move(stmt.field("value").as_node_mutable().field("value"));
        // The delegated iterable may itself contain a nested `yield from`
        // expression; the checker rejects that, nothing to rewrite here.
        std::string var = "__yield_from_" + std::to_string(counter_++);

        AstNode yield_node("Yield", span);
        yield_node.set_field("value", node_val(make_name(var, "Load", span)));
        AstNode yield_stmt("Expr", span);
        yield_stmt.set_field("value", node_val(std::move(yield_node)));

        std::vector<AstValue> body;
        body.push_back(node_val(std::move(yield_stmt)));

        AstNode loop("For", span);
        loop.set_field("target", node_val(make_name(var, "Store", span)));
        loop.set_field("iter", std::move(iterable));
        loop.set_field("body", AstValue(std::move(body)));
        loop.set_field("orelse", AstValue(std::vector<AstValue>{}));
        loop.set_field("type_comment", AstValue());
        return loop;
    }
};

}  // namespace

void desugar_yield_from_statements(AstNode& module_ast) {
    Desugarer d;
    d.walk(module_ast);
}

}  // namespace natpy::frontend
