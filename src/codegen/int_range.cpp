#include "int_range.h"

#include "evaluation_order.h"

#include <algorithm>

#include "evaluation_order.h"

namespace natpy::codegen {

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
    const AstNode* func = n.ast != nullptr ? n.ast->child("func") : nullptr;
    return func != nullptr && func->kind() == "Name" && func->string_field("id").value_or("") == name &&
           !n.annotations.callee_name_rebound && n.children.size() == 1;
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

IntRange int_range(const TypedNode& n, const KnownInts& known) {
    if (!is_python_int_operand(n.type) || !n.annotations.conversions.empty() || n.annotations.narrowed_from.has_value()) {
        return {};
    }
    const IntRange any = n.type->id.name == "bool" ? IntRange{0, 1} : IntRange{};
    switch (n.kind) {
        case TypedNodeKind::Constant: {
            const AstValue* v = n.ast != nullptr ? n.ast->get("value") : nullptr;
            return v != nullptr && v->is_int() && !v->is_bool() ? IntRange{v->as_int(), v->as_int()} : any;
        }
        case TypedNodeKind::Name: {
            auto it = n.ast != nullptr ? known.find(n.ast->string_field("id").value_or("")) : known.end();
            return it != known.end() ? it->second : any;
        }
        case TypedNodeKind::Call: {
            // No container has more items than half the address space has bytes.
            if (reads_length(n)) return {0, kMax / 2};
            if (calls_builtin(n, "ord")) return {0, 0x10FFFF};
            return any;
        }
        case TypedNodeKind::IfExp:
            return n.children.size() == 3 ? around(int_range(n.children[1], known), int_range(n.children[2], known)) : any;
        case TypedNodeKind::UnaryOp: {
            const AstNode* op = n.ast != nullptr ? n.ast->child("op") : nullptr;
            if (op == nullptr || op->kind() != "USub" || n.children.size() != 1) return any;
            return int_range_of("Sub", {0, 0}, int_range(n.children[0], known)).value_or(any);
        }
        case TypedNodeKind::BinOp: {
            const AstNode* op = n.ast != nullptr ? n.ast->child("op") : nullptr;
            if (op == nullptr || n.children.size() != 2 || n.annotations.resolved_dunder.has_value() ||
                !is_python_int_operand(n.children[0].type) || !is_python_int_operand(n.children[1].type)) {
                return any;
            }
            const IntRange l = int_range(n.children[0], known);
            const IntRange r = int_range(n.children[1], known);
            const std::string& kind = op->kind();
            if (kind == "Mod" && r.lo > 0) return {0, r.hi - 1};
            if (kind == "FloorDiv" && r.lo > 0) return {l.lo < 0 ? l.lo : 0, l.hi < 0 ? -1 : l.hi / r.lo};
            if (kind == "BitAnd" && (l.lo >= 0 || r.lo >= 0)) {
                return {0, l.lo < 0 ? r.hi : r.lo < 0 ? l.hi : std::min(l.hi, r.hi)};
            }
            if (kind == "RShift" && l.lo >= 0) return {0, l.hi};
            return int_range_of(kind, l, r).value_or(any);
        }
        default:
            return any;
    }
}

IntRange range_variable(const TypedNode& range_call, int64_t step, const KnownInts& known) {
    const std::vector<TypedNode>& args = range_call.children;
    if (args.empty()) return {};
    const IntRange start = args.size() == 1 ? IntRange{0, 0} : int_range(args[0], known);
    const IntRange stop = int_range(args.size() == 1 ? args[0] : args[1], known);
    if (step > 0) return {start.lo, stop.hi == kMin ? kMin : std::max(start.lo, stop.hi - 1)};
    return {stop.lo == kMax ? kMax : std::min(start.hi, stop.lo + 1), start.hi};
}

}  // namespace natpy::codegen
