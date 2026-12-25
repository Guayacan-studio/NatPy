// shape_verify_test.cpp -- unit tests of src/analysis/shape_verify.{h,cpp}: a node that has not the children its kind
// promises, which only a bug of the checker makes, stops natpy (pipeline.md S5.4).
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "../../src/analysis/shape_verify.h"
#include "test_check.h"

using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::ir::TypedModule;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;

namespace {

// Syntax of `kind` where `fields` holds one node each and `lists` one list each of `length` nodes.
AstNode syntax(const std::string& kind, const std::vector<std::string>& fields = {},
               const std::vector<std::pair<std::string, size_t>>& lists = {}) {
    AstNode n(kind, {});
    for (const std::string& f : fields) n.set_field(f, AstValue(std::make_unique<AstNode>("Name", natpy::diagnostics::SourceSpan{})));
    for (const auto& [name, length] : lists) {
        std::vector<AstValue> items;
        for (size_t i = 0; i < length; ++i) {
            items.emplace_back(std::make_unique<AstNode>("comprehension", natpy::diagnostics::SourceSpan{}));
        }
        n.set_field(name, AstValue(std::move(items)));
    }
    return n;
}

TypedNode node(TypedNodeKind kind, const AstNode* ast, size_t children) {
    static const AstNode leaf = syntax("Name");
    TypedNode n;
    n.kind = kind;
    n.ast = ast;
    for (size_t i = 0; i < children; ++i) {
        TypedNode c;
        c.kind = TypedNodeKind::Name;
        c.ast = &leaf;
        n.children.push_back(std::move(c));
    }
    return n;
}

std::string failure(const TypedModule& module) {
    try {
        natpy::analysis::verify_shape(module);
    } catch (const std::logic_error& e) {
        return e.what();
    }
    return "";
}
std::string failure(TypedNode statement) {
    TypedModule module;
    module.top_level.kind = TypedNodeKind::Block;
    module.top_level.children.push_back(std::move(statement));
    return failure(module);
}

// `kind` over `ast` takes exactly `right` children.
void takes(TypedNodeKind kind, const AstNode& ast, size_t right) {
    NATPY_CHECK_EQ(failure(node(kind, &ast, right)), std::string());
    NATPY_CHECK(failure(node(kind, &ast, right + 1)).find("internal error") == 0);
    if (right > 0) NATPY_CHECK(!failure(node(kind, &ast, right - 1)).empty());
}

void test_statements() {
    takes(TypedNodeKind::Assign, syntax("Assign", {"value"}, {{"targets", 2}}), 3);
    takes(TypedNodeKind::AnnAssign, syntax("AnnAssign"), 1);
    takes(TypedNodeKind::AnnAssign, syntax("AnnAssign", {"value"}), 2);
    takes(TypedNodeKind::Return, syntax("Return"), 0);
    takes(TypedNodeKind::Return, syntax("Return", {"value"}), 1);
    takes(TypedNodeKind::Raise, syntax("Raise", {"exc", "cause"}), 2);
    takes(TypedNodeKind::While, syntax("While", {"test"}), 2);
    takes(TypedNodeKind::While, syntax("While", {"test"}, {{"orelse", 2}}), 3);
    takes(TypedNodeKind::For, syntax("For", {"iter"}, {{"orelse", 1}}), 4);
    takes(TypedNodeKind::Assert, syntax("Assert", {"test", "msg"}), 2);
    takes(TypedNodeKind::Try, syntax("Try", {}, {{"handlers", 2}, {"orelse", 1}, {"finalbody", 3}}), 5);
    takes(TypedNodeKind::Delete, syntax("Delete", {}, {{"targets", 2}}), 2);
    takes(TypedNodeKind::ExprStmt, syntax("Expr"), 1);
    takes(TypedNodeKind::AugAssign, syntax("AugAssign", {"target", "value"}), 2);
    AstNode item = syntax("AugAssign", {"value"});  // `x[k] += v` reads `x[k]` through a node of its own
    item.set_field("target", AstValue(std::make_unique<AstNode>("Subscript", natpy::diagnostics::SourceSpan{})));
    takes(TypedNodeKind::AugAssign, item, 3);
    takes(TypedNodeKind::FunctionDef, syntax("FunctionDef"), 1);
    // A dead `else` is left out.
    const AstNode branch = syntax("If", {"test"}, {{"orelse", 1}});
    NATPY_CHECK(failure(node(TypedNodeKind::If, &branch, 2)).empty());
    NATPY_CHECK(failure(node(TypedNodeKind::If, &branch, 3)).empty());
    NATPY_CHECK(!failure(node(TypedNodeKind::If, &branch, 1)).empty());
}

void test_expressions() {
    takes(TypedNodeKind::BinOp, syntax("BinOp"), 2);
    takes(TypedNodeKind::Subscript, syntax("Subscript"), 2);
    takes(TypedNodeKind::Compare, syntax("Compare", {}, {{"comparators", 2}}), 3);
    takes(TypedNodeKind::IfExp, syntax("IfExp"), 3);
    takes(TypedNodeKind::SliceExpr, syntax("Slice", {"lower", "step"}), 2);
    takes(TypedNodeKind::ListComp, syntax("ListComp", {}, {{"generators", 2}}), 5);
    takes(TypedNodeKind::DictComp, syntax("DictComp", {}, {{"generators", 1}}), 4);
    const AstNode dict = syntax("Dict");
    NATPY_CHECK(failure(node(TypedNodeKind::DictExpr, &dict, 4)).empty());
    NATPY_CHECK(!failure(node(TypedNodeKind::DictExpr, &dict, 3)).empty());
    AstNode name = syntax("Attribute");
    NATPY_CHECK(failure(node(TypedNodeKind::Attribute, &name, 0)).empty());
    NATPY_CHECK(!failure(node(TypedNodeKind::Attribute, &name, 2)).empty());
    const AstNode both = syntax("BoolOp", {}, {{"values", 3}});
    NATPY_CHECK(failure(node(TypedNodeKind::BoolOp, &both, 1)).empty());
    NATPY_CHECK(!failure(node(TypedNodeKind::BoolOp, &both, 0)).empty());
    NATPY_CHECK(!failure(node(TypedNodeKind::BoolOp, &both, 4)).empty());
    name.set_field("ctx", AstValue(std::make_unique<AstNode>("Store", natpy::diagnostics::SourceSpan{})));
    takes(TypedNodeKind::Attribute, name, 1);
    TypedNode call = node(TypedNodeKind::Call, &name, 0);
    NATPY_CHECK(failure(call).empty());
    call.annotations.stdlib_intrinsic_call = "replace";
    NATPY_CHECK(!failure(call).empty());
    // The values `functools.partial` binds follow the body.
    TypedNode partial = node(TypedNodeKind::Lambda, &name, 2);
    partial.annotations.lambda_init_captures = {"a"};
    NATPY_CHECK(failure(partial).empty());
    partial.annotations.lambda_init_captures = {"a", "b"};
    NATPY_CHECK(!failure(partial).empty());
    // A conditional whose test is decided has only the arm that runs.
    TypedNode decided = node(TypedNodeKind::IfExp, &both, 2);
    decided.annotations.dead_branch = true;
    NATPY_CHECK(failure(decided).empty());
}

void test_syntax() {
    NATPY_CHECK(!failure(node(TypedNodeKind::Name, nullptr, 0)).empty());
    NATPY_CHECK(failure(node(TypedNodeKind::Unpack, nullptr, 0)).empty());
    // The functions and the default values of a module are checked too.
    TypedModule module;
    module.top_level.kind = TypedNodeKind::Block;
    module.functions["f"].body = node(TypedNodeKind::Block, nullptr, 1);
    const AstNode value = syntax("Constant");
    module.default_values[&value].value = node(TypedNodeKind::Constant, &value, 0);
    NATPY_CHECK_EQ(failure(module), std::string());
    module.default_values[&value].value = node(TypedNodeKind::UnaryOp, &value, 0);
    NATPY_CHECK(!failure(module).empty());
    module.default_values.clear();
    module.functions["f"].body.children[0].ast = nullptr;
    NATPY_CHECK(!failure(module).empty());
}

}  // namespace

int main() {
    test_statements();
    test_expressions();
    test_syntax();
    return natpy::test::finish("shape_verify_test");
}
