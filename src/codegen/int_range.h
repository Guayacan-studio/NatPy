// int_range.h -- what values an `int` expression can take, as far as its shape and what its locals hold tell
// (analysis/local_ints.h), so that S6b writes `a + b` where the sum cannot pass 64 bits and natpy_iadd(a, b) elsewhere
// (primitives.md §2.6).
#pragma once

#include <cstdint>
#include <optional>
#include <string>

#include "../ir/typed_ir.h"

namespace natpy::codegen {

using natpy::ir::IntRange;

// More items than any container or str holds: half the address space has fewer bytes.
inline constexpr int64_t kMaxLength = std::numeric_limits<int64_t>::max() / 2;

// The values of `n` where the program evaluates it: any, unless it is a non-nullable Python `int` or `bool`.
IntRange int_range(const natpy::ir::TypedNode& n);

// What `n`, a BinOp or an AugAssign, computes from two such operands.
IntRange int_result(const natpy::ir::TypedNode& n);

// The values of `lhs <op> rhs`, `op` one of "Add", "Sub", "Mult"; nullopt when one may not fit in 64 bits.
std::optional<IntRange> int_range_of(const std::string& op, const IntRange& lhs, const IntRange& rhs);

// `base ** exp` for an `exp` of 0 or more; nullopt when it leaves 64 bits.
std::optional<int64_t> exact_power(int64_t base, int64_t exp);

// The values of the variable of `for x in range(...)`, `range_call` its source.
IntRange range_variable(const natpy::ir::TypedNode& range_call);

}  // namespace natpy::codegen
