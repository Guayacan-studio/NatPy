// ownership_verify_test.cpp -- unit tests of src/analysis/operand_use.{h,cpp}, ownership_verify.{h,cpp} and the lookups
// they share: what a call does with its operands, and which facts contradict each other (ownership-ir.md §3, §7). The harness runs the check
// over every fixture, where it stays silent.
#include <map>
#include <stdexcept>
#include <string>
#include <utility>

#include "../../src/analysis/interface_lookup.h"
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

// The same for a default value, which no statement is around; the functions before it are sound.
bool reports_default(TypedNode value, const std::string& what) {
    TypedModule module = module_of(node(TypedNodeKind::Pass));
    module.functions["f"].body = node(TypedNodeKind::Block);
    const natpy::frontend::AstNode* key = value.ast;
    module.default_values[key].value = std::move(value);
    natpy::diagnostics::DiagnosticSink sink;
    NATPY_CHECK(!natpy::analysis::verify_ownership(module, sink));
    return sink.size() == 1 && sink.front().message.find(what) != std::string::npos;
}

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
    natpy::frontend::AstNode part("Name", {});
    part.set_field("id", natpy::frontend::AstValue(std::string("part")));
    TypedNode pinned = moved();
    pinned.ast = &part;
    pinned.annotations.pin_read = true;
    NATPY_CHECK(reports(node(TypedNodeKind::ExprStmt, {pinned}), "the value of 'part' is both moved and pinned"));
    TypedNode number = moved();
    number.type = kInt;
    NATPY_CHECK(reports(node(TypedNodeKind::ExprStmt, {number}), "no handle"));
    NATPY_CHECK(reports(node(TypedNodeKind::ExprStmt, {node(TypedNodeKind::TupleExpr, {moved(), node(TypedNodeKind::Name)})}),
                        "reads it again"));
    // A generator is owned, whatever its items are.
    number.type->is_generator = true;
    NATPY_CHECK_EQ(verify(node(TypedNodeKind::ExprStmt, {number})), std::string());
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
    // `return level.value` returns the variable; `f(level.value)` and an attribute of nothing do not.
    const TypedNode value = node(TypedNodeKind::Attribute, {moved(Consume::Return)});
    NATPY_CHECK_EQ(verify(node(TypedNodeKind::Return, {value})), std::string());
    NATPY_CHECK(reports(node(TypedNodeKind::ExprStmt, {value}), "no returned variable"));
    NATPY_CHECK(reports_default(value, "no returned variable"));
    NATPY_CHECK(reports_default(moved(Consume::Return), "no returned variable"));
    // What is returned is the variable itself, not a new handle made from it.
    TypedNode narrowed = moved(Consume::Return);
    narrowed.annotations.narrowed_from = kPart;
    NATPY_CHECK(reports(node(TypedNodeKind::Return, {narrowed}), "no returned variable"));
    converted.annotations.consume = Consume::Return;
    NATPY_CHECK(reports(node(TypedNodeKind::Return, {converted}), "no returned variable"));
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
    operand.type.reset();
    NATPY_CHECK(reports(node(TypedNodeKind::Subscript, {operand}), "no handle"));
    operand.annotations.use = Use::Whole;
    NATPY_CHECK(reports(node(TypedNodeKind::BinOp, {operand}), "takes nothing"));
    // Nothing around it reads it.
    NATPY_CHECK(reports_default(operand, "takes nothing"));
    number.annotations.use = Use::Object;
    NATPY_CHECK(reports(node(TypedNodeKind::Subscript, {number}), "no handle"));
}

// What a pass asks about a callee and a type (interface_lookup.h, queries.h).
void test_lookups() {
    std::map<std::string, ResolvedInterface> interfaces;
    natpy::sema::ClassInterface part;
    part.id = kPart.id;
    part.methods.emplace_back();
    part.methods[0].name = "size";
    interfaces["m"].classes.emplace("Part", part);
    natpy::sema::ClassInterface* owner = nullptr;
    NATPY_CHECK_EQ(natpy::analysis::function_of(interfaces, "m::Part.size", &owner).name, std::string("size"));
    NATPY_CHECK(owner == &interfaces["m"].classes.at("Part"));
    // A key that names nothing is a bug of the pass that made it.
    for (const char* missing : {"m::Part.weight", "m::Whole.size", "m::size", "n::size", "size", "m::Part.size#0"}) {
        bool thrown = false;
        try {
            natpy::analysis::function_of(interfaces, missing);
        } catch (const std::out_of_range&) {
            thrown = true;
        }
        NATPY_CHECK(thrown);
    }
    // The type of a generator is its items', marked.
    ResolvedType slices = type(TypeId{"builtins", "slice", {}});
    NATPY_CHECK(natpy::analysis::is_class(slices, "builtins", "slice"));
    slices.is_generator = true;
    NATPY_CHECK(!natpy::analysis::is_class(slices, "builtins", "slice"));
    NATPY_CHECK(!natpy::analysis::is_handle_type(slices));
}

}  // namespace

int main() {
    test_lookups();
    test_moves();
    test_returns();
    test_uses();
    return natpy::test::finish("ownership_verify_test");
}
