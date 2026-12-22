#pragma once

// Shared, type-agnostic index/slice normalization helpers used by every
// sequence-like runtime type (list[T]/bytearray/bytes's own raw storage
// access, StringStorage, ...). Pulled out of collections.h into its own header so
// string.h can depend on these without creating a string.h <-> collections.h
// include cycle: collections.h already includes string.h (PythonHasher /
// PythonEquator's generic `Ref<T>` dunder dispatch needs StringStorage to be
// a complete type for its concept checks), so string.h cannot include
// collections.h back. Neither of these helpers (nor Slice/NormalizedRange)
// touches StringStorage or any container type -- they operate purely on
// size_t/int64_t -- so this header has no dependency on either string.h or
// collections.h and both can include it safely.

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <optional>
#include <stdexcept>

#include "detail/exception_fwd.h"

namespace NatPy {
namespace rt {

// `what` is the IndexError message, CPython's per-type text (e.g. "list index out of range"). An index already in
// [0, length) -- the usual case -- costs one unsigned comparison (a negative index wraps to a huge value and fails
// it); only then is a negative index wrapped Python's way, and anything still out of range raises. Kept inline in
// full: an optimizer that knows `index >= 0` folds the whole thing to the comparison.
constexpr size_t natpy_normalize_and_check_index(int64_t index, size_t length,
                                           const char* what = "index out of range") {
    if (static_cast<uint64_t>(index) < length) [[likely]] {
        return static_cast<size_t>(index);
    }
    if (index < 0 && index + static_cast<int64_t>(length) >= 0) {
        return static_cast<size_t>(index + static_cast<int64_t>(length));
    }
    natpy_throw_index_error(what);
}

// Emitted as a pure, lightweight value type.
struct Slice {
    std::optional<int64_t> start;
    std::optional<int64_t> stop;
    std::optional<int64_t> step;

    constexpr Slice(std::optional<int64_t> start_val = std::nullopt,
                     std::optional<int64_t> stop_val  = std::nullopt,
                     std::optional<int64_t> step_val  = std::nullopt)
        : start(start_val), stop(stop_val), step(step_val) {}
};

struct NormalizedRange {
    int64_t start;
    int64_t stop;
    int64_t step;
    int64_t length;
};

// DEVIATION from the docs' literal collections.md snippet: that version
// computed a defaulted start/stop sentinel (e.g. def_stop = -1 for a
// reverse slice with no explicit stop) and then ran the same "negative
// wrapping" adjustment over it as over a user-supplied value. That conflates
// two different meanings of a negative -1: "the caller wrote -1" (wrap to
// bounds_len - 1, i.e. the last element) vs. "no stop was given, and for a
// reverse slice the walk should run through index 0 inclusive" (must stay
// -1, unwrapped). Reusing one code path for both breaks exactly the
// my_list[::-1] case the docs claim works "automatically, no special
// handling" (control-flow.md's own worked example). This version only
// applies the negative-wrap/clamp adjustment to explicitly-supplied
// start/stop values, matching CPython's PySlice_AdjustIndices semantics;
// defaulted bounds are used as-is.
constexpr NormalizedRange natpy_normalize_slice(const Slice& slice, int64_t bounds_len) {
    int64_t step = slice.step.value_or(1);
    if (step == 0) natpy_throw_value_error("slice step cannot be zero");
    // CPython clamps the step to -PY_SSIZE_T_MAX, so `-step` below never overflows.
    if (step < -INT64_MAX) step = -INT64_MAX;

    int64_t start;
    if (!slice.start.has_value()) {
        start = (step > 0) ? 0 : bounds_len - 1;
    } else {
        start = *slice.start;
        if (start < 0) {
            start += bounds_len;
            if (start < 0) start = (step > 0) ? 0 : -1;
        } else if (start >= bounds_len) {
            start = (step > 0) ? bounds_len : bounds_len - 1;
        }
    }

    int64_t stop;
    if (!slice.stop.has_value()) {
        stop = (step > 0) ? bounds_len : -1;
    } else {
        stop = *slice.stop;
        if (stop < 0) {
            stop += bounds_len;
            if (stop < 0) stop = (step > 0) ? 0 : -1;
        } else if (stop >= bounds_len) {
            stop = (step > 0) ? bounds_len : bounds_len - 1;
        }
    }

    // Calculate length of the final sliced output array.
    int64_t length = 0;
    // `(stop - start - 1) / step + 1` rather than the rounded-up quotient, which overflows for a step
    // near INT64_MAX.
    if (step > 0 && start < stop) {
        length = (stop - start - 1) / step + 1;
    } else if (step < 0 && start > stop) {
        length = (start - stop - 1) / (-step) + 1;
    }

    return NormalizedRange{start, stop, step, length};
}


// The item count of `len` items repeated `n` times (0 when `n` is not positive), or -1 when that many items of
// `item_size` bytes exceed the address space: the caller raises what CPython raises for its type.
inline int64_t natpy_repeated_len(size_t len, int64_t n, size_t item_size) noexcept {
    if (n <= 0 || len == 0) return 0;
    const uint64_t most = static_cast<uint64_t>(PTRDIFF_MAX) / item_size;
    if (static_cast<uint64_t>(n) > most / len) return -1;
    return static_cast<int64_t>(len) * n;
}

// Fills `to[0, total)`, whose first `k` items are in place, by doubling what is there.
template <typename T>
void natpy_fill_repeated(T* to, size_t k, size_t total) noexcept {
    for (size_t done = k; done < total;) {
        const size_t step = done < total - done ? done : total - done;
        std::memcpy(static_cast<void*>(to + done), to, step * sizeof(T));
        done += step;
    }
}

} // namespace rt
} // namespace NatPy

