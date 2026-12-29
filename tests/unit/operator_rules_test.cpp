// operator_rules_test.cpp -- unit tests of src/sema/operator_rules.{h,cpp} (operator-ir.md): how an operator computes where
// a type is missing, a type parameter is another scope's, or a class of the hierarchy has no interface. What programs show
// is in tests/cases/.
#include <map>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "../../src/analysis/queries.h"
#include "../../src/sema/operator_rules.h"
#include "test_check.h"

using natpy::ir::Arithmetic;
using natpy::ir::Membership;
using natpy::ir::TypedAnnotations;
using natpy::ir::TypedNode;
using natpy::sema::ClassInterface;
using natpy::sema::OperatorScope;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedType;
using natpy::sema::ResolvedTypeParam;
using natpy::sema::TypeCategory;
using natpy::sema::TypeId;
using ComparePair = TypedAnnotations::ComparePair;
using Rule = ComparePair::Rule;
using Type = std::optional<ResolvedType>;

namespace {

ResolvedType handle(TypeId id) {
    ResolvedType t;
    t.id = std::move(id);
    t.category = TypeCategory::Reference;
    return t;
}
ResolvedType number(const char* name) {
    ResolvedType t = handle({"", name, {}});
    t.category = TypeCategory::Value;
    return t;
}
ResolvedType param(const char* name) {
    ResolvedType t = handle({"", name, {}});
    t.is_type_param = t.id.is_type_param = true;
    return t;
}

ClassInterface cls(const char* name, std::vector<std::string> dunders, std::vector<TypeId> bases = {}) {
    ClassInterface ci;
    ci.id = {"m", name, {}};
    for (std::string& d : dunders) {
        ResolvedFunction f;
        f.name = std::move(d);
        ci.methods.push_back(std::move(f));
    }
    for (TypeId& b : bases) {
        ci.bases.emplace_back();
        ci.bases.back().id = std::move(b);
    }
    return ci;
}

// class Div: __truediv__; class Sub(Div); class Half: __rtruediv__; class Fails(Exception): __rtruediv__; class Plain
OperatorScope scope() {
    static const std::map<std::string, ClassInterface> classes = {
        {"Div", cls("Div", {"__truediv__"})},
        {"Sub", cls("Sub", {}, {{"m", "Div", {}}})},
        {"Half", cls("Half", {"__rtruediv__"})},
        {"Fails", cls("Fails", {"__rtruediv__"}, {{"", "Exception", {}}})},
        {"Plain", cls("Plain", {})},
        {"Kid", cls("Kid", {}, {{"m", "Plain", {}}})},
    };
    static const std::map<std::string, ResolvedTypeParam> params = [] {
        std::map<std::string, ResolvedTypeParam> out;
        for (const char* c : {"Div", "Sub", "Half", "Fails", "Plain", "Kid"}) {
            ResolvedTypeParam p;
            p.name = std::string("T") + c;
            p.bound = handle({"m", c, {}});
            out.emplace(p.name, p);
        }
        ResolvedTypeParam open;
        open.name = "T";
        out.emplace("T", open);
        return out;
    }();
    return {[](const TypeId& id) {
                const auto it = classes.find(id.name);
                return it != classes.end() ? &it->second : nullptr;
            },
            [](const std::string& name) {
                const auto it = params.find(name);
                return it != params.end() ? &it->second : nullptr;
            }};
}

Arithmetic divide(const Type& l, const Type& r) {
    return natpy::sema::binary_arithmetic("Div", l, r, number("float"), TypedAnnotations{}, scope());
}

void test_bounds() {
    NATPY_CHECK(divide(param("TDiv"), number("int")) == Arithmetic::BoundDunder);
    NATPY_CHECK(divide(param("TSub"), number("int")) == Arithmetic::BoundDunder);  // declared by its base
    NATPY_CHECK(divide(number("int"), param("THalf")) == Arithmetic::BoundReflected);
    // The left bound has no such dunder, nor has a runtime class above it an interface.
    NATPY_CHECK(divide(param("TPlain"), param("THalf")) == Arithmetic::BoundReflected);
    NATPY_CHECK(divide(param("TKid"), param("THalf")) == Arithmetic::BoundReflected);
    NATPY_CHECK(divide(param("TFails"), param("TFails")) == Arithmetic::BoundReflected);
    // Neither a parameter without a bound nor one of another scope says more than that it is one.
    NATPY_CHECK(divide(param("T"), number("int")) == Arithmetic::Float);
    NATPY_CHECK(divide(param("Other"), number("int")) == Arithmetic::Float);
    NATPY_CHECK(natpy::sema::binary_arithmetic("Add", param("Other"), number("int"), param("Other"), TypedAnnotations{}, scope()) ==
                Arithmetic::Generic);
}

void test_membership() {
    const ResolvedType needle = number("int");
    NATPY_CHECK(natpy::sema::membership_in(needle, handle({"builtins", "list", {needle.id}}), scope()) == Membership::Items);
    NATPY_CHECK(natpy::sema::membership_in(needle, param("TPlain"), scope()) == Membership::Dunder);
    NATPY_CHECK(natpy::sema::membership_in(needle, param("T"), scope()) == Membership::Dunder);
    NATPY_CHECK(natpy::sema::membership_in(needle, param("Other"), scope()) == Membership::Dunder);
}

ComparePair compare(const Type& l, const std::string& op, const Type& r) {
    static const natpy::frontend::AstNode syntax("Name", {});
    TypedNode ln, rn;
    ln.type = l;
    rn.type = r;
    ln.ast = rn.ast = &syntax;
    ComparePair pair;
    natpy::sema::settle_compare_pair(pair, op, ln, rn, scope());
    return pair;
}

void test_untyped_operands() {
    // A function's name and a lambda's untyped parameter have no type.
    NATPY_CHECK(compare(std::nullopt, "Eq", std::nullopt).rule == Rule::Function);
    NATPY_CHECK(compare(std::nullopt, "Eq", param("T")).rule == Rule::DynamicEq);
    NATPY_CHECK(compare(param("T"), "Eq", std::nullopt).rule == Rule::DynamicEq);
    NATPY_CHECK(compare(param("T"), "Eq", param("T")).rule == Rule::Equator);
    NATPY_CHECK(compare(std::nullopt, "Lt", param("TPlain")).rule == Rule::BoundOrder);
    NATPY_CHECK(compare(param("TPlain"), "Lt", std::nullopt).rule == Rule::BoundOrder);
    NATPY_CHECK(compare(param("TPlain"), "Lt", param("TPlain")).rule == Rule::Operands);
    NATPY_CHECK(compare(std::nullopt, "Is", number("bool")).rule == Rule::Operands);
    NATPY_CHECK(compare(param("Other"), "Is", number("bool")).rule == Rule::HeldBool);
    NATPY_CHECK(!natpy::analysis::is_nullable(std::nullopt));
}

void test_enum_members() {
    // A parameter annotated with the bare `IntEnum`, whose members are ints in C++, and an `object`.
    const ResolvedType member = number("IntEnum");
    NATPY_CHECK(compare(member, "Is", member).rule == Rule::Operands);
    const ComparePair held = compare(member, "Is", handle({"", "object", {}}));
    NATPY_CHECK(held.rule == Rule::HeldMember && held.reflected);
}

}  // namespace

int main() {
    test_bounds();
    test_membership();
    test_untyped_operands();
    test_enum_members();
    return natpy::test::finish("operator_rules_test");
}
