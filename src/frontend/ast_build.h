// ast_build.h -- the nodes that the passes which rewrite the AST put into it, in the shape both parsers give them.
#pragma once

#include <memory>
#include <string>
#include <utility>
#include <vector>

#include "ast.h"

namespace natpy::frontend::ast_build {

using natpy::diagnostics::SourceSpan;

inline AstValue node_val(AstNode n) { return AstValue(std::make_unique<AstNode>(std::move(n))); }

template <typename... Nodes>
std::vector<AstValue> node_list(Nodes... nodes) {
    std::vector<AstValue> out;
    (out.push_back(std::move(nodes)), ...);
    return out;
}

inline AstNode make_name(const std::string& id, const std::string& ctx_kind, const SourceSpan& span) {
    AstNode n("Name", span);
    n.set_field("id", AstValue(id));
    n.set_field("ctx", node_val(AstNode(ctx_kind, span)));
    return n;
}

inline AstNode make_attribute(AstValue value, const std::string& attr, const std::string& ctx_kind, const SourceSpan& span) {
    AstNode n("Attribute", span);
    n.set_field("value", std::move(value));
    n.set_field("attr", AstValue(attr));
    n.set_field("ctx", node_val(AstNode(ctx_kind, span)));
    return n;
}

inline AstNode make_call(AstValue func, std::vector<AstValue> args, const SourceSpan& span) {
    AstNode n("Call", span);
    n.set_field("func", std::move(func));
    n.set_field("args", AstValue(std::move(args)));
    n.set_field("keywords", AstValue(std::vector<AstValue>{}));
    return n;
}

// A literal; a null `value` is None.
inline AstNode make_constant(AstValue value, const SourceSpan& span) {
    AstNode n("Constant", span);
    n.set_field("value", std::move(value));
    n.set_field("kind", AstValue());
    return n;
}

inline AstNode make_assign(AstValue target, AstValue value, const SourceSpan& span) {
    AstNode n("Assign", span);
    n.set_field("targets", AstValue(node_list(std::move(target))));
    n.set_field("value", std::move(value));
    n.set_field("type_comment", AstValue());
    return n;
}

inline AstNode make_expr_stmt(AstValue value, const SourceSpan& span) {
    AstNode n("Expr", span);
    n.set_field("value", std::move(value));
    return n;
}

inline AstNode make_unary(const std::string& op, AstValue operand, const SourceSpan& span) {
    AstNode n("UnaryOp", span);
    n.set_field("op", node_val(AstNode(op, span)));
    n.set_field("operand", std::move(operand));
    return n;
}

inline AstNode make_boolop(const std::string& op, std::vector<AstValue> values, const SourceSpan& span) {
    AstNode n("BoolOp", span);
    n.set_field("op", node_val(AstNode(op, span)));
    n.set_field("values", AstValue(std::move(values)));
    return n;
}

inline AstNode make_compare(AstValue left, const std::string& op, AstValue right, const SourceSpan& span) {
    AstNode n("Compare", span);
    n.set_field("left", std::move(left));
    n.set_field("ops", AstValue(node_list(node_val(AstNode(op, span)))));
    n.set_field("comparators", AstValue(node_list(std::move(right))));
    return n;
}

inline AstNode make_subscript(AstValue value, AstValue slice, const SourceSpan& span) {
    AstNode n("Subscript", span);
    n.set_field("value", std::move(value));
    n.set_field("slice", std::move(slice));
    n.set_field("ctx", node_val(AstNode("Load", span)));
    return n;
}

inline AstNode make_if(AstValue test, std::vector<AstValue> body, std::vector<AstValue> orelse, const SourceSpan& span) {
    AstNode n("If", span);
    n.set_field("test", std::move(test));
    n.set_field("body", AstValue(std::move(body)));
    n.set_field("orelse", AstValue(std::move(orelse)));
    return n;
}

}  // namespace natpy::frontend::ast_build
