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
    const AstNode* v = stmt.child("value");
    return v != nullptr && v->kind() == "YieldFrom";
}

class Desugarer {
public:
    void walk(AstNode& node) {
        for (auto& [name, value] : node.fields_mutable()) {
            (void)name;
            if (value.is_node()) {
                walk(value.as_node_mutable());
            } else if (value.is_list()) {
                for (AstValue& item : value.as_list_mutable()) {
                    if (!item.is_node()) continue;
                    if (is_yield_from_stmt(item.as_node())) {
                        item = node_val(build_loop(item.as_node_mutable()));
                    } else {
                        walk(item.as_node_mutable());
                    }
                }
            }
        }
    }

private:
    size_t counter_ = 0;

    AstNode build_loop(AstNode& stmt) {
        SourceSpan span = stmt.span();
        AstNode& yf = stmt.get_mutable("value")->as_node_mutable();
        AstValue iterable = std::move(*yf.get_mutable("value"));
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
