#include "int_range.h"

#include <algorithm>

#include "evaluation_order.h"

namespace natpy::codegen {

using natpy::analysis::is_builtin_value;
using natpy::analysis::is_name;
using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;

namespace {

constexpr int64_t kMin = std::numeric_limits<int64_t>::min();
constexpr int64_t kMax = std::numeric_limits<int64_t>::max();

std::optional<int64_t> checked_add(int64_t a, int64_t b) {
    if (b > 0 ? a > kMax - b : a < kMin - b) return std::nullopt;
    return a + b;
}

std::optional<int64_t> checked_mul(int64_t a, int64_t b) {
    if (a == 0 || b == 0) return 0;
    if (a == kMin || b == kMin) return std::nullopt;
    const int64_t most = kMax / (b > 0 ? b : -b);
    if ((a > 0 ? a : -a) > most) return std::nullopt;
    return a * b;
}

IntRange around(IntRange a, IntRange b) { return {std::min(a.lo, b.lo), std::max(a.hi, b.hi)}; }

// A call of the builtin `name`, not of something else the program calls so.
bool calls_builtin(const TypedNode& n, const char* name) {
    return is_name(&n.ast->node("func"), name) && !n.annotations.callee_name_rebound;
}

}  // namespace

std::optional<IntRange> int_range_of(const std::string& op, const IntRange& lhs, const IntRange& rhs) {
    if (op == "Add") {
        const std::optional<int64_t> lo = checked_add(lhs.lo, rhs.lo);
        const std::optional<int64_t> hi = checked_add(lhs.hi, rhs.hi);
        if (!lo.has_value() || !hi.has_value()) return std::nullopt;
        return IntRange{*lo, *hi};
    }
    if (op == "Sub") {
        if (rhs.lo == kMin) return std::nullopt;
        return int_range_of("Add", lhs, {-rhs.hi, -rhs.lo});
    }
    if (op != "Mult") return std::nullopt;
    std::optional<IntRange> out;
    for (int64_t a : {lhs.lo, lhs.hi}) {
        for (int64_t b : {rhs.lo, rhs.hi}) {
            const std::optional<int64_t> p = checked_mul(a, b);
            if (!p.has_value()) return std::nullopt;
            out = out.has_value() ? around(*out, {*p, *p}) : IntRange{*p, *p};
        }
    }
    return out;
}

std::optional<int64_t> exact_power(int64_t base, int64_t exp) {
    if (exp > 2 && base >= -1 && base <= 1) exp = 2 - exp % 2;  // any other base leaves 64 bits within 63 steps
    std::optional<int64_t> result = 1;
    for (; exp > 0 && result.has_value(); --exp) result = checked_mul(*result, base);
    return result;
}

IntRange int_range(const TypedNode& n) {
    if (!is_python_int_operand(n.type) || n.annotations.narrowed_from.has_value()) return {};
    const IntRange any = n.type->id.name == "bool" ? IntRange{0, 1} : IntRange{};
    switch (n.kind) {
        case TypedNodeKind::Constant:
            if (const AstValue& v = *n.ast->get("value"); v.is_int()) {
                return {v.as_int(), v.as_int()};
            } else if (v.is_bool()) {
                return {v.as_bool(), v.as_bool()};
            }
            return any;  // 2**63, which only a negation or a native slot takes
        case TypedNodeKind::Name:
        case TypedNodeKind::Attribute:
            if (const std::optional<IntRange>& held = n.annotations.int_values) {
                return {std::max(held->lo, any.lo), std::min(held->hi, any.hi)};
            }
            return any;
        case TypedNodeKind::NamedExpr:
            return int_range(n.children[0]);
        case TypedNodeKind::Subscript:
            return is_builtin_value(n.children[0].type, {"bytes", "bytearray"}) ? IntRange{0, 255} : any;
        case TypedNodeKind::Call: {
            if (reads_length(n)) return {0, kMaxLength};
            if (calls_builtin(n, "ord")) return {0, 0x10FFFF};
            if (n.annotations.is_multi_arg_max_min_call) {
                const bool least = is_name(&n.ast->node("func"), "min");
                IntRange out = int_range(n.children[0]);
                for (const TypedNode& c : n.children) {
                    const IntRange r = int_range(c);
                    out = least ? IntRange{std::min(out.lo, r.lo), std::min(out.hi, r.hi)}
                                : IntRange{std::max(out.lo, r.lo), std::max(out.hi, r.hi)};
                }
                return out;
            }
            return any;
        }
        case TypedNodeKind::IfExp:
            return n.children.size() == 3 ? around(int_range(n.children[1]), int_range(n.children[2])) : any;
        case TypedNodeKind::UnaryOp: {
            if (n.ast->node("op").kind() != "USub") return any;
            return int_range_of("Sub", {0, 0}, int_range(n.children[0])).value_or(any);
        }
        case TypedNodeKind::BinOp:
            return n.annotations.resolved_dunder.has_value() ? any : int_result(n);
        default:
            return any;
    }
}

IntRange int_result(const TypedNode& n) {
    const IntRange l = int_range(n.children[0]);
    const IntRange r = int_range(n.children[1]);
    const std::string& kind = n.ast->node("op").kind();
    if (kind == "Mod" && r.lo > 0) return {0, r.hi - 1};
    if (kind == "FloorDiv" && r.lo > 0) return {l.lo < 0 ? l.lo : 0, l.hi < 0 ? -1 : l.hi / r.lo};
    if (kind == "BitAnd" && (l.lo >= 0 || r.lo >= 0)) {
        return {0, l.lo < 0 ? r.hi : r.lo < 0 ? l.hi : std::min(l.hi, r.hi)};
    }
    if (kind == "RShift" && l.lo >= 0) return {0, l.hi};
    if (kind == "LShift" && r.lo >= 0 && r.hi < 63) {
        return int_range_of("Mult", l, {int64_t{1} << r.lo, int64_t{1} << r.hi}).value_or(IntRange{});
    }
    if (kind == "Pow" && l.lo == l.hi && r.lo == r.hi && r.lo >= 0) {
        const std::optional<int64_t> p = exact_power(l.lo, r.lo);
        return p.has_value() ? IntRange{*p, *p} : IntRange{};
    }
    return int_range_of(kind, l, r).value_or(IntRange{});
}

IntRange range_variable(const TypedNode& range_call) {
    const std::vector<TypedNode>& args = range_call.children;
    const IntRange start = args.size() == 1 ? IntRange{0, 0} : int_range(args[0]);
    const IntRange stop = int_range(args.size() == 1 ? args[0] : args[1]);
    const IntRange step = args.size() == 3 ? int_range(args[2]) : IntRange{1, 1};
    if (step.lo > 0) return {start.lo, std::max(start.lo, std::max(stop.hi, kMin + 1) - 1)};
    if (step.hi < 0) return {std::min(start.hi, std::min(stop.lo, kMax - 1) + 1), start.hi};
    return {};
}

}  // namespace natpy::codegen
