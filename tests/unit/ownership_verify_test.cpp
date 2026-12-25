// ownership_verify_test.cpp -- unit tests of src/analysis/operand_use.{h,cpp} and ownership_verify.{h,cpp}: what a call
// does with its operands, and which facts contradict each other (ownership-ir.md §3, §7). The harness runs the check
// over every fixture, where it stays silent.
#include <map>
#include <string>
#include <utility>

#include "../../src/analysis/operand_use.h"
#include "../../src/analysis/ownership_verify.h"
#include "test_check.h"

using natpy::ir::ConversionKind;
using natpy::ir::TypedAnnotations;
using natpy::ir::TypedModule;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;
using natpy::sema::ResolvedInterface;
using natpy::sema::ResolvedType;
using natpy::sema::TypeCategory;
using natpy::sema::TypeId;
using Consume = TypedAnnotations::Consume;
using Use = TypedAnnotations::Use;

namespace {

ResolvedType type(TypeId id, TypeCategory category = TypeCategory::Reference) {
    ResolvedType t;
    t.id = std::move(id);
    t.category = category;
    return t;
}

const ResolvedType kPart = type(TypeId{"m", "Part", {}});
const ResolvedType kInt = type(TypeId{"", "int", {}}, TypeCategory::Value);

TypedNode node(TypedNodeKind kind, std::vector<TypedNode> children = {}) {
    static const natpy::frontend::AstNode syntax("Name", {});
    TypedNode n;
    n.kind = kind;
    n.ast = &syntax;
    n.type = kPart;
    n.children = std::move(children);
    return n;
}

TypedNode moved(Consume how = Consume::Move) {
    TypedNode n = node(TypedNodeKind::Name);
    n.annotations.consume = how;
    return n;
}

TypedModule module_of(TypedNode statement) {
    TypedModule module;
    module.top_level = node(TypedNodeKind::Block, {std::move(statement)});
    return module;
}

std::string verify(TypedNode statement) {
    natpy::diagnostics::DiagnosticSink sink;
    const bool ok = natpy::analysis::verify_ownership(module_of(std::move(statement)), sink);
    NATPY_CHECK_EQ(ok, sink.empty());
    return sink.empty() ? "" : sink.front().message;
}

bool reports(TypedNode statement, const std::string& what) { return verify(std::move(statement)).find(what) != std::string::npos; }

TypedNode after_pass(TypedNode statement) {
    TypedModule module = module_of(std::move(statement));
    natpy::analysis::run_operand_use(module, std::map<std::string, ResolvedInterface>{});
    natpy::diagnostics::DiagnosticSink sink;
    NATPY_CHECK(natpy::analysis::verify_ownership(module, sink));
    return module.top_level.children[0];
}

void test_moves() {
    NATPY_CHECK_EQ(verify(node(TypedNodeKind::ExprStmt, {moved()})), std::string());
    TypedNode field = moved();
    field.kind = TypedNodeKind::Attribute;
    NATPY_CHECK(reports(node(TypedNodeKind::ExprStmt, {field}), "no variable"));
    TypedNode pinned = moved();
    pinned.annotations.pin_read = true;
    NATPY_CHECK(reports(node(TypedNodeKind::ExprStmt, {pinned}), "both moved and pinned"));
    TypedNode number = moved();
    number.type = kInt;
    NATPY_CHECK(reports(node(TypedNodeKind::ExprStmt, {number}), "no handle"));
    NATPY_CHECK(reports(node(TypedNodeKind::ExprStmt, {node(TypedNodeKind::TupleExpr, {moved(), node(TypedNodeKind::Name)})}),
                        "reads it again"));
    TypedNode cursor = node(TypedNodeKind::Name);
    cursor.annotations.storage = TypedAnnotations::Storage::Borrow;
    NATPY_CHECK(reports(node(TypedNodeKind::Block, {cursor, node(TypedNodeKind::ExprStmt, {moved()})}), "owns nothing"));
    TypedNode lent = node(TypedNodeKind::Name);
    lent.annotations.deref_borrow_read = lent.annotations.pin_read = true;
    NATPY_CHECK(reports(lent, "both lent and pinned"));
}

void test_returns() {
    const TypedNode ret = after_pass(node(TypedNodeKind::Return, {moved()}));
    NATPY_CHECK(ret.children[0].annotations.consume == Consume::Return);
    // A conversion makes a new handle, which the move has to reach.
    TypedNode converted = moved();
    converted.annotations.conversions.set(ConversionKind::Box);
    NATPY_CHECK(after_pass(node(TypedNodeKind::Return, {converted})).children[0].annotations.consume == Consume::Move);
    NATPY_CHECK(reports(node(TypedNodeKind::ExprStmt, {moved(Consume::Return)}), "no returned variable"));
}

void test_uses() {
    TypedNode tuple = node(TypedNodeKind::TupleExpr, {node(TypedNodeKind::Name), node(TypedNodeKind::Unpack)});
    tuple = after_pass(node(TypedNodeKind::ExprStmt, {tuple})).children[0];
    NATPY_CHECK(tuple.children[0].annotations.use == Use::Whole);
    NATPY_CHECK(tuple.children[1].annotations.use == Use::Value);
    TypedNode number = node(TypedNodeKind::Name);
    number.type = kInt;
    TypedNode subscript = node(TypedNodeKind::Subscript, {node(TypedNodeKind::Name), number});
    subscript = after_pass(node(TypedNodeKind::ExprStmt, {subscript})).children[0];
    NATPY_CHECK(subscript.children[0].annotations.use == Use::Object);
    NATPY_CHECK(subscript.children[1].annotations.use == Use::Value);
    TypedNode operand = node(TypedNodeKind::Name);
    operand.annotations.use = Use::Object;
    NATPY_CHECK(reports(node(TypedNodeKind::BinOp, {operand}), "reads no object"));
    operand.annotations.use = Use::Whole;
    NATPY_CHECK(reports(node(TypedNodeKind::BinOp, {operand}), "takes nothing"));
    number.annotations.use = Use::Object;
    NATPY_CHECK(reports(node(TypedNodeKind::Subscript, {number}), "no handle"));
}

}  // namespace

int main() {
    test_moves();
    test_returns();
    test_uses();
    return natpy::test::finish("ownership_verify_test");
}
