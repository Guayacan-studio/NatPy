#include "shape_verify.h"

#include <stdexcept>
#include <string>

#include "queries.h"

namespace natpy::analysis {
namespace {

using natpy::frontend::AstNode;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;

size_t count(const AstNode& n, const char* field) {
    return n.list(field).size();
}
size_t has(const AstNode& n, const char* field) {
    return n.child(field) != nullptr ? 1 : 0;
}
size_t block(const AstNode& n, const char* field) {
    return n.list(field).empty() ? 0 : 1;
}

size_t comprehension_children(const AstNode& n, size_t results) {
    size_t children = results;
    for (const AstNode& g : n.nodes("generators")) children += 2 + count(g, "ifs");
    return children;
}

bool well_formed(const TypedNode& n) {
    const size_t have = n.children.size();
    if (n.kind == TypedNodeKind::Block || n.kind == TypedNodeKind::Unpack) return true;
    if (n.ast == nullptr) return false;
    const AstNode& ast = *n.ast;
    const bool decided = n.annotations.dead_branch.has_value();
    switch (n.kind) {
        case TypedNodeKind::FunctionDef: return have == 1 + n.annotations.nested_def_defaults.size();
        case TypedNodeKind::Assign: return have == count(ast, "targets") + 1;
        case TypedNodeKind::AnnAssign: return have == 1 + has(ast, "value");
        case TypedNodeKind::AugAssign: return have == 2 + is_kind(ast.child("target"), "Subscript");  // read apart
        case TypedNodeKind::Return: return have == has(ast, "value");
        case TypedNodeKind::Raise: return have == has(ast, "exc") + has(ast, "cause");
        case TypedNodeKind::If: return have == 2 || have == 2 + block(ast, "orelse");  // a dead `else` is left out
        case TypedNodeKind::While: return have == 2 + block(ast, "orelse");
        case TypedNodeKind::For: return have == 3 + block(ast, "orelse");
        case TypedNodeKind::Assert: return have == 1 + has(ast, "msg");
        case TypedNodeKind::Try:
            return have == 1 + count(ast, "handlers") + block(ast, "orelse") + block(ast, "finalbody");
        case TypedNodeKind::Delete: return have == count(ast, "targets");
        case TypedNodeKind::Yield:
        case TypedNodeKind::ExprStmt:
        case TypedNodeKind::UnaryOp:
        case TypedNodeKind::NamedExpr: return have == 1;
        case TypedNodeKind::BinOp:
        case TypedNodeKind::Subscript: return have == 2;
        case TypedNodeKind::BoolOp: return have >= 1 && have <= count(ast, "values");
        case TypedNodeKind::Compare: return n.annotations.constant_bool.has_value() || have == 1 + count(ast, "comparators");
        // A module's variable has no object; it cannot be assigned through the module.
        case TypedNodeKind::Attribute: return have == 1 || (have == 0 && !is_kind(ast.child("ctx"), "Store"));
        case TypedNodeKind::IfExp: return have == (decided ? 2 : 3);
        case TypedNodeKind::Call: return have > 0 || !n.annotations.stdlib_intrinsic_call.has_value();
        case TypedNodeKind::Lambda: return have >= 1 + n.annotations.lambda_init_captures.size();
        case TypedNodeKind::DictExpr: return have % 2 == 0;
        case TypedNodeKind::SliceExpr: return have == has(ast, "lower") + has(ast, "upper") + has(ast, "step");
        case TypedNodeKind::ListComp:
        case TypedNodeKind::SetComp: return have == comprehension_children(ast, 1);
        case TypedNodeKind::DictComp: return have == comprehension_children(ast, 2);
        default: return true;
    }
}

void check(const TypedNode& n) {
    if (!well_formed(n)) {
        throw std::logic_error("internal error: the node of the " + (n.ast != nullptr ? n.ast->kind() : "expression") +
                               " on line " + std::to_string(n.span.line.value_or(0)) + " has " +
                               std::to_string(n.children.size()) + " children");
    }
    for (const TypedNode& c : n.children) check(c);
}

}  // namespace

void verify_shape(const natpy::ir::TypedModule& module) {
    check(module.top_level);
    for (const auto& [name, function] : module.functions) check(function.body);
    for (const auto& [ast, value] : module.default_values) check(value.value);
}

}  // namespace natpy::analysis
