// int_range_test.cpp -- unit tests of src/codegen/int_range.{h,cpp}: the range given to an operation holds every result
// of operands within theirs, and there is none as soon as one result leaves 64 bits. What programs show is in
// tests/cases/int_arithmetic_fits.py.
#include <cstdint>
#include <limits>
#include <memory>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "../../src/codegen/int_range.h"
#include "test_check.h"

using namespace natpy::codegen;
using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;

namespace {

constexpr int64_t kMin = std::numeric_limits<int64_t>::min();
constexpr int64_t kMax = std::numeric_limits<int64_t>::max();

// An integer of 128 bits, which MSVC has none of: what a sum, a difference or a product is, exactly.
struct Wide {
    bool negative = false;
    uint64_t high = 0;
    uint64_t low = 0;

    bool fits() const { return high == 0 && (negative ? low <= uint64_t{1} << 63 : low < uint64_t{1} << 63); }
    int64_t value() const { return static_cast<int64_t>(negative ? 0 - low : low); }
};
uint64_t magnitude(int64_t v) { return v < 0 ? 0 - static_cast<uint64_t>(v) : static_cast<uint64_t>(v); }

Wide sum(int64_t a, int64_t b, bool negate_b) {
    const bool bn = (b < 0) != negate_b;
    const uint64_t x = magnitude(a), y = magnitude(b);
    if ((a < 0) == bn) return {bn, x + y < x ? uint64_t{1} : 0, x + y};
    return x >= y ? Wide{a < 0, 0, x - y} : Wide{bn, 0, y - x};
}
Wide product(int64_t a, int64_t b) {
    const uint64_t x = magnitude(a), y = magnitude(b);
    const uint64_t cross = (x >> 32) * (y & 0xFFFFFFFF), other = (x & 0xFFFFFFFF) * (y >> 32);
    const uint64_t lows = (x & 0xFFFFFFFF) * (y & 0xFFFFFFFF);
    const uint64_t middle = (lows >> 32) + (cross & 0xFFFFFFFF) + (other & 0xFFFFFFFF);
    return {(a < 0) != (b < 0), (x >> 32) * (y >> 32) + (cross >> 32) + (other >> 32) + (middle >> 32), x * y};
}
Wide exact(const std::string& op, int64_t a, int64_t b) { return op == "Mult" ? product(a, b) : sum(a, b, op == "Sub"); }

const std::vector<int64_t> kPoints = {kMin, kMin + 1, kMin / 2 - 1, kMin / 2, -3037000500, -3, -1, 0, 1, 2,
                                      3037000499, 3037000500, kMax / 2, kMax / 2 + 1, kMax - 1, kMax};

bool holds(const IntRange& r, int64_t v) { return r.lo <= v && v <= r.hi; }

void test_sums_and_products() {
    for (const std::string op : {"Add", "Sub", "Mult"}) {
        for (size_t a = 0; a < kPoints.size(); ++a) {
            for (size_t b = a; b < kPoints.size(); ++b) {
                for (size_t c = 0; c < kPoints.size(); ++c) {
                    for (size_t d = c; d < kPoints.size(); ++d) {
                        const auto got = int_range_of(op, {kPoints[a], kPoints[b]}, {kPoints[c], kPoints[d]});
                        bool sound = true;
                        for (const size_t x : {a, (a + b) / 2, b}) {
                            for (const size_t y : {c, (c + d) / 2, d}) {
                                const Wide w = exact(op, kPoints[x], kPoints[y]);
                                if (got.has_value() && !(w.fits() && holds(*got, w.value()))) sound = false;
                            }
                        }
                        if (!sound) NATPY_CHECK_EQ(op + " of " + std::to_string(a) + ".." + std::to_string(b) + " and " +
                                                       std::to_string(c) + ".." + std::to_string(d), "");
                    }
                }
            }
        }
    }
    const auto is = [](const std::optional<IntRange>& r, int64_t lo, int64_t hi) {
        return r.has_value() && r->lo == lo && r->hi == hi;
    };
    NATPY_CHECK(is(int_range_of("Add", {kMax - 1, kMax - 1}, {1, 1}), kMax, kMax));
    NATPY_CHECK(!int_range_of("Add", {0, kMax}, {0, 1}).has_value());
    NATPY_CHECK(!int_range_of("Add", {kMin, 0}, {-1, 0}).has_value());
    NATPY_CHECK(is(int_range_of("Sub", {kMin + 1, 0}, {1, 1}), kMin, -1));
    NATPY_CHECK(!int_range_of("Sub", {kMin, 0}, {1, 1}).has_value());
    NATPY_CHECK(!int_range_of("Sub", {-5, -5}, {kMin, 0}).has_value());  // no range is claimed though it fits
    NATPY_CHECK(is(int_range_of("Mult", {-3, 2}, {-5, 7}), -21, 15));
    NATPY_CHECK(is(int_range_of("Mult", {0, 0}, {kMin, kMax}), 0, 0));
    NATPY_CHECK(!int_range_of("Mult", {-1, -1}, {kMin, kMin}).has_value());
    NATPY_CHECK(!int_range_of("Div", {1, 1}, {1, 1}).has_value());
}

void test_powers() {
    NATPY_CHECK(exact_power(2, 62) == int64_t{1} << 62);
    NATPY_CHECK(!exact_power(2, 63).has_value());
    NATPY_CHECK(exact_power(10, 18) == 1000000000000000000);
    NATPY_CHECK(!exact_power(10, 19).has_value());
    NATPY_CHECK(exact_power(7, 0) == 1);
    NATPY_CHECK(exact_power(-1, kMax) == -1 && exact_power(-1, kMax - 1) == 1 && exact_power(0, kMax) == 0);
}

// ---- expressions ----

std::unique_ptr<AstNode> syntax(const std::string& kind) {
    return std::make_unique<AstNode>(kind, natpy::diagnostics::SourceSpan{});
}
natpy::sema::ResolvedType number(const char* name) {
    natpy::sema::ResolvedType t;
    t.id = {"", name, {}};
    t.category = natpy::sema::TypeCategory::Value;
    return t;
}
TypedNode name_of(const IntRange& range, const char* type = "int") {
    static const auto ast = syntax("Name");
    TypedNode n;
    n.kind = TypedNodeKind::Name;
    n.ast = ast.get();
    n.type = number(type);
    n.annotations.int_values = range;
    return n;
}
TypedNode binary(const AstNode& ast, TypedNode l, TypedNode r) {
    TypedNode n;
    n.kind = TypedNodeKind::BinOp;
    n.ast = &ast;
    n.type = number("int");
    n.children.push_back(std::move(l));
    n.children.push_back(std::move(r));
    return n;
}

// Python's value of `a <op> b`; nullopt where it raises or is no int.
std::optional<int64_t> python(const std::string& op, int64_t a, int64_t b) {
    if (op == "FloorDiv" || op == "Mod") {
        if (b == 0) return std::nullopt;
        const int64_t m = ((a % b) + b) % b;
        return op == "Mod" ? m : (a - m) / b;
    }
    if (op == "BitAnd") return a & b;
    if (op == "BitOr") return a | b;
    if (op == "Pow") return b < 0 ? std::nullopt : exact_power(a, b);
    if (op == "LShift") return b < 0 ? std::nullopt : std::optional(a * (int64_t{1} << b));
    if (op == "RShift") return b < 0 ? std::nullopt : std::optional(a >> b);
    return exact(op, a, b).value();
}

void test_operators() {
    for (const std::string op : {"Add", "Sub", "Mult", "FloorDiv", "Mod", "BitAnd", "BitOr", "LShift", "RShift", "Pow"}) {
        auto ast = syntax("BinOp");
        ast->set_field("op", AstValue(syntax(op)));
        for (int64_t a = -5; a <= 5; ++a) {
            for (int64_t b = a; b <= 5; ++b) {
                for (int64_t c = -5; c <= 5; ++c) {
                    for (int64_t d = c; d <= 5; ++d) {
                        const IntRange got = int_range(binary(*ast, name_of({a, b}), name_of({c, d})));
                        bool sound = true;
                        for (int64_t x = a; x <= b; ++x) {
                            for (int64_t y = c; y <= d; ++y) {
                                const auto v = python(op, x, y);
                                if (v.has_value() && !holds(got, *v)) sound = false;
                            }
                        }
                        if (!sound) NATPY_CHECK_EQ(op + " of " + std::to_string(a) + ".." + std::to_string(b) + " and " +
                                                       std::to_string(c) + ".." + std::to_string(d), "");
                    }
                }
            }
        }
    }
    auto shift = syntax("BinOp");
    shift->set_field("op", AstValue(syntax("LShift")));
    NATPY_CHECK_EQ(int_range(binary(*shift, name_of({1, 1}), name_of({0, 62}))).hi, int64_t{1} << 62);
    NATPY_CHECK_EQ(int_range(binary(*shift, name_of({1, 1}), name_of({0, 63}))).lo, kMin);
    NATPY_CHECK_EQ(int_range(binary(*shift, name_of({2, 2}), name_of({0, 62}))).lo, kMin);
    auto power = syntax("BinOp");
    power->set_field("op", AstValue(syntax("Pow")));
    NATPY_CHECK_EQ(int_range(binary(*power, name_of({2, 2}), name_of({63, 63}))).hi, kMax);
}

void test_names() {
    NATPY_CHECK_EQ(int_range(name_of({3, 9})).hi, int64_t{9});
    NATPY_CHECK_EQ(int_range(name_of({}, "bool")).hi, int64_t{1});
    NATPY_CHECK_EQ(int_range(name_of({1, 1}, "bool")).lo, int64_t{1});
    NATPY_CHECK_EQ(int_range(name_of({3, 9}, "float")).hi, kMax);
    TypedNode unread = name_of({});
    unread.annotations.int_values.reset();
    NATPY_CHECK_EQ(int_range(unread).lo, kMin);
    TypedNode narrowed = name_of({3, 9});
    narrowed.annotations.narrowed_from = number("object");
    NATPY_CHECK_EQ(int_range(narrowed).hi, kMax);
}

void test_range_variables() {
    TypedNode call;
    const auto variable = [&](std::vector<IntRange> args) {
        call.children.clear();
        for (const IntRange& a : args) call.children.push_back(name_of(a));
        return range_variable(call);
    };
    NATPY_CHECK_EQ(variable({{}}).hi, kMax - 1);
    NATPY_CHECK_EQ(variable({{kMin, kMin}}).hi, int64_t{0});
    NATPY_CHECK_EQ(variable({{2, 4}, {7, 9}}).lo, int64_t{2});
    NATPY_CHECK_EQ(variable({{2, 4}, {7, 9}}).hi, int64_t{8});
    NATPY_CHECK_EQ(variable({{9, 9}, {0, 0}, {-3, -1}}).lo, int64_t{1});
    NATPY_CHECK_EQ(variable({{9, 9}, {0, 0}, {-3, -1}}).hi, int64_t{9});
    NATPY_CHECK_EQ(variable({{9, 9}, {kMax, kMax}, {-3, -1}}).lo, int64_t{9});
    NATPY_CHECK_EQ(variable({{0, 0}, {9, 9}, {-1, 1}}).hi, kMax);
}

}  // namespace

int main() {
    test_sums_and_products();
    test_powers();
    test_operators();
    test_names();
    test_range_variables();
    return natpy::test::finish("int_range_test");
}
