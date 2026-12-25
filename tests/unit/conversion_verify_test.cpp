// conversion_verify_test.cpp -- unit tests of src/analysis/conversion_verify.{h,cpp}: which chains reach their slot
// and which are reported (conversion-ir.md §4). The harness runs the check over every fixture, where it stays silent.
#include <initializer_list>
#include <map>
#include <string>
#include <utility>

#include "../../src/analysis/conversion_verify.h"
#include "../../src/sema/settle_conversions.h"
#include "test_check.h"

using natpy::ir::ConversionKind;
using natpy::ir::TypedModule;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;
using natpy::sema::ClassInterface;
using natpy::sema::ResolvedInterface;
using natpy::sema::ResolvedType;
using natpy::sema::TypeCategory;
using natpy::sema::TypeId;

namespace {

ResolvedType type(TypeId id, bool nullable = false) {
    ResolvedType t;
    t.id = std::move(id);
    t.category = TypeCategory::Reference;
    t.set_nullable(nullable);
    return t;
}

const TypeId kInt{"", "int", {}};
const TypeId kFloat{"", "float", {}};
const TypeId kObject{"", "object", {}};
const TypeId kBase{"m", "Base", {}};
const TypeId kSub{"m", "Sub", {}};
const TypeId kValue{"m", "Value", {}};
const TypeId kEnum{"m", "Color", {}};

TypedNode value(const ResolvedType& have, const ResolvedType& slot) {
    TypedNode n;
    n.kind = TypedNodeKind::Name;
    n.type = have;
    n.annotations.slot = slot;
    return n;
}

// Gives every node a syntax node to point at.
void with_syntax(TypedNode& n) {
    static const natpy::frontend::AstNode syntax("Name", {});
    if (n.kind != TypedNodeKind::Block) n.ast = &syntax;
    for (TypedNode& c : n.children) with_syntax(c);
}

std::string verify(TypedNode n, bool syntax = true) {
    if (syntax) with_syntax(n);
    std::map<std::string, ResolvedInterface> interfaces;
    ClassInterface base;
    base.id = kBase;
    ClassInterface sub;
    sub.id = kSub;
    sub.bases = {{kBase}};
    interfaces["m"].classes.emplace("Base", base);
    interfaces["m"].classes.emplace("Sub", sub);
    ClassInterface plain;
    plain.id = kValue;
    plain.is_value_type = true;
    interfaces["m"].classes.emplace("Value", plain);
    ClassInterface members;
    members.id = kEnum;
    members.enum_kind = natpy::sema::EnumKind::Plain;
    interfaces["m"].classes.emplace("Color", members);
    TypedModule module;
    module.top_level.kind = TypedNodeKind::Block;
    module.top_level.children.push_back(std::move(n));
    natpy::diagnostics::DiagnosticSink sink;
    const bool ok = natpy::analysis::verify_conversions(module, interfaces, sink);
    NATPY_CHECK_EQ(ok, sink.empty());
    return sink.empty() ? "" : sink.front().message;
}

void test_implicit_flows() {
    NATPY_CHECK_EQ(verify(value(type(kInt), type(kInt))), std::string());
    NATPY_CHECK_EQ(verify(value(type(kInt), type(kInt, true))), std::string());
    NATPY_CHECK_EQ(verify(value(type(kInt), type(kFloat))), std::string());
    NATPY_CHECK_EQ(verify(value(type(kSub), type(kBase))), std::string());
    NATPY_CHECK(verify(value(type(kFloat), type(kInt))).find("reaches a 'int' slot as 'float'") != std::string::npos);
    NATPY_CHECK(!verify(value(type(kBase), type(kSub))).empty());
    NATPY_CHECK(!verify(value(type(kSub, true), type(kSub))).empty());
}

// std::tuple converts a handle to an `object` one, and nothing else.
void test_tuple_slots() {
    const auto pair = [](TypeId first) { return type({"", "tuple", {std::move(first), kInt}}); };
    TypeId nullable_sub = kSub;
    nullable_sub.nullable = true;
    NATPY_CHECK_EQ(verify(value(pair(kSub), pair(kObject))), std::string());
    NATPY_CHECK_EQ(verify(value(pair(kSub), pair(kBase))), std::string());
    for (const TypeId& first : {kValue, kEnum, kInt, nullable_sub}) NATPY_CHECK(!verify(value(pair(first), pair(kObject))).empty());
}

void test_syntax() {
    NATPY_CHECK(verify(value(type(kInt), type(kInt)), /*syntax=*/false).find("has no syntax") != std::string::npos);
}

void test_steps() {
    TypedNode unboxed = value(type(kInt), type(kObject));
    NATPY_CHECK(verify(unboxed).find("conversions: none") != std::string::npos);
    unboxed.annotations.conversions.set(ConversionKind::Box);
    NATPY_CHECK_EQ(verify(unboxed), std::string());
    // A box that is not what the slot holds.
    TypedNode boxed = value(type(kInt), type(kInt));
    boxed.annotations.conversions.set(ConversionKind::Box);
    NATPY_CHECK(verify(boxed).find("conversions: box") != std::string::npos);
    // A nullable value's box stays nullable.
    TypedNode nullable = value(type(kInt, true), type(kObject));
    nullable.annotations.conversions.set(ConversionKind::Box);
    NATPY_CHECK(!verify(nullable).empty());
}

natpy::ir::Flow flow(const ResolvedType& slot, std::initializer_list<ConversionKind> steps) {
    natpy::ir::Flow f;
    for (ConversionKind k : steps) f.conversions.set(k);
    f.slot = slot;
    return f;
}

void test_branches() {
    TypedNode cond;
    cond.kind = TypedNodeKind::IfExp;
    cond.type = type(kObject);
    cond.children = {TypedNode{}, value(type(kInt), type(kInt)), value(type(kSub), type(kSub))};
    cond.children[1].annotations.join = flow(type(kObject), {ConversionKind::Box});
    cond.children[2].annotations.join = {natpy::sema::conversion_steps(type(kSub), type(kObject)), type(kObject)};
    NATPY_CHECK_EQ(verify(cond), std::string());
    cond.children[1].annotations.join = flow(type(kObject), {});
    NATPY_CHECK(!verify(cond).empty());
    // Nothing says that this branch is not None.
    cond.type = type(kBase);
    cond.children[1] = value(type(kSub, true), type(kSub, true));
    cond.children[1].annotations.join = flow(type(kBase), {ConversionKind::Unwrap});
    NATPY_CHECK(verify(cond).find("conversions: unwrap") != std::string::npos);
}

void test_comparison_operands() {
    TypedNode compare;
    compare.kind = TypedNodeKind::Compare;
    compare.children = {value(type(kInt), type(kInt)), value(type(kInt), type(kInt)), value(type(kObject), type(kObject))};
    natpy::ir::TypedAnnotations::ComparePair first;
    natpy::ir::TypedAnnotations::ComparePair second;
    second.left = flow(type(kObject), {ConversionKind::Box});
    compare.annotations.compare_pairs = {first, second};
    NATPY_CHECK_EQ(verify(compare), std::string());
    compare.annotations.compare_pairs[1].left = flow(type(kObject), {});
    NATPY_CHECK(!verify(compare).empty());
}

// A key read at a narrower type than its declared one, and an unpacking's target.
void test_reads() {
    auto lookup = [](const TypeId&) -> const ClassInterface* { return nullptr; };
    TypedNode read;
    read.kind = TypedNodeKind::Name;
    read.type = type(kSub);
    read.annotations.narrowed_from = type(kObject, true);
    NATPY_CHECK(!verify(read).empty());
    read.annotations.narrowing = natpy::sema::narrowing_steps(type(kObject, true), type(kSub), lookup);
    NATPY_CHECK(read.annotations.narrowing.has(ConversionKind::Downcast));
    NATPY_CHECK_EQ(verify(read), std::string());
    // The unwrap alone leaves it at its declared class.
    read.annotations.narrowing = natpy::sema::narrowing_steps(type(kObject, true), type(kObject), lookup);
    NATPY_CHECK(verify(read).find("conversions: unwrap") != std::string::npos);

    TypedNode target;
    target.kind = TypedNodeKind::Name;
    target.type = type(kObject);
    target.annotations.unpacked_from = type(kInt);
    NATPY_CHECK(!verify(target).empty());
    target.annotations.conversions.set(ConversionKind::Box);
    NATPY_CHECK_EQ(verify(target), std::string());
}

}  // namespace

int main() {
    test_implicit_flows();
    test_tuple_slots();
    test_syntax();
    test_steps();
    test_branches();
    test_comparison_operands();
    test_reads();
    return natpy::test::finish("conversion_verify_test");
}
