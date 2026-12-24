// int_range.h -- what values an `int` expression can take, as far as its own shape tells, so that S6b writes `a + b`
// where the sum cannot pass 64 bits and natpy_iadd(a, b) elsewhere (primitives.md §4.1).
#pragma once

#include <cstdint>
#include <limits>
#include <map>
#include <optional>
#include <string>

#include "../ir/typed_ir.h"

namespace natpy::codegen {

// The integers from `lo` to `hi`, both included; any `int` by default.
struct IntRange {
    int64_t lo = std::numeric_limits<int64_t>::min();
    int64_t hi = std::numeric_limits<int64_t>::max();
};

// The range of a local that nothing assigns while it is in scope: a range loop's own variable.
using KnownInts = std::map<std::string, IntRange>;

// The values of `n`, a non-nullable Python `int` or `bool`.
IntRange int_range(const natpy::ir::TypedNode& n, const KnownInts& known);

// The values of `lhs <op> rhs`, `op` one of "Add", "Sub", "Mult"; nullopt when one may not fit in 64 bits.
std::optional<IntRange> int_range_of(const std::string& op, const IntRange& lhs, const IntRange& rhs);

// The values of the variable of `for x in range(...)`, `range_call` its source; `step` its literal step.
IntRange range_variable(const natpy::ir::TypedNode& range_call, int64_t step, const KnownInts& known);

}  // namespace natpy::codegen
