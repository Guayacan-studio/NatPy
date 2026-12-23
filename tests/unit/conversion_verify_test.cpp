// conversion_verify_test.cpp -- unit tests of src/analysis/conversion_verify.{h,cpp}: which chains reach their slot
// and which are reported (conversion-ir.md §4). The harness runs the check over every fixture, where it stays silent.
#include <map>
#include <string>
#include <utility>

#include "../../src/analysis/conversion_verify.h"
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

TypedNode value(const ResolvedType& have, const ResolvedType& slot) {
    TypedNode n;
    n.kind = TypedNodeKind::Name;
    n.type = have;
    n.annotations.slot = slot;
    return n;
}

std::string verify(TypedNode n) {
    std::map<std::string, ResolvedInterface> interfaces;
    ClassInterface base;
    base.id = kBase;
    ClassInterface sub;
    sub.id = kSub;
    sub.bases = {{kBase}};
    interfaces["m"].classes.emplace("Base", base);
    interfaces["m"].classes.emplace("Sub", sub);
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

void test_branches() {
    TypedNode cond;
    cond.kind = TypedNodeKind::IfExp;
    cond.type = type(kBase, true);
    cond.annotations.slot = type(kBase);
    cond.children = {TypedNode{}, value(type(kBase), type(kBase)), value(type(kSub), type(kBase))};
    NATPY_CHECK_EQ(verify(cond), std::string());
    cond.children[2].type = type(kInt);
    cond.children[2].annotations.slot.reset();
    NATPY_CHECK(!verify(cond).empty());
}

}  // namespace

int main() {
    test_implicit_flows();
    test_steps();
    test_branches();
    return natpy::test::finish("conversion_verify_test");
}
