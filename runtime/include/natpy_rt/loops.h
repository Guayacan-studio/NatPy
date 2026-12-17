// Frozen-region helpers (docs/04-compiler-internals/refcount-elision.md, Phases 3f-3g): the one-time index
// guards of a region and the raw element access of hoisted byte and array storage.
#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>

namespace NatPy::rt {

// An int64 that remembers whether computing it overflowed. A region's index guard evaluates an affine index at
// the corners of its loop box with it: no overflow at any corner means none anywhere in the box.
struct natpy_ck {
    int64_t v = 0;
    bool bad = false;
    constexpr natpy_ck() = default;
    constexpr natpy_ck(int64_t x) : v(x) {}
    constexpr natpy_ck(int64_t x, bool b) : v(x), bad(b) {}
};

constexpr natpy_ck operator+(natpy_ck a, natpy_ck b) {
    const bool o = (b.v > 0 && a.v > std::numeric_limits<int64_t>::max() - b.v) ||
                   (b.v < 0 && a.v < std::numeric_limits<int64_t>::min() - b.v);
    return {o ? 0 : a.v + b.v, a.bad || b.bad || o};
}
constexpr natpy_ck operator-(natpy_ck a, natpy_ck b) {
    const bool o = (b.v < 0 && a.v > std::numeric_limits<int64_t>::max() + b.v) ||
                   (b.v > 0 && a.v < std::numeric_limits<int64_t>::min() + b.v);
    return {o ? 0 : a.v - b.v, a.bad || b.bad || o};
}
constexpr natpy_ck operator-(natpy_ck a) { return natpy_ck(0) - a; }
constexpr natpy_ck operator*(natpy_ck a, natpy_ck b) {
    constexpr int64_t kMax = std::numeric_limits<int64_t>::max();
    constexpr int64_t kMin = std::numeric_limits<int64_t>::min();
    bool o = false;
    if (a.v > 0) {
        o = b.v > 0 ? a.v > kMax / b.v : b.v < kMin / a.v;
    } else if (a.v < 0) {
        o = b.v > 0 ? a.v < kMin / b.v : (b.v != 0 && a.v < kMax / b.v);
    }
    return {o ? 0 : a.v * b.v, a.bad || b.bad || o};
}

// The index `r` of a region evaluated once, at entry: in [0, len) without overflow.
inline bool natpy_index_ok(int64_t len, natpy_ck r) { return !r.bad && r.v >= 0 && r.v < len; }

// An index affine in the `K` loop variables of a region, each over `[lo[k], stop[k])` with bounds fixed for the
// whole region: in [0, len) at every point the loops can reach. An affine function takes its extremes at the
// corners of the box, and so does every sub-expression of it, so checking the corners with overflow detection
// proves the whole box. A loop that never runs reaches no point.
template <size_t K, class F>
inline bool natpy_index_box_ok(int64_t len, const int64_t (&lo)[K], const int64_t (&stop)[K], F&& f) {
    for (size_t k = 0; k < K; ++k) {
        if (stop[k] <= lo[k]) return true;
    }
    natpy_ck at[K];
    for (uint32_t corner = 0; corner < (uint32_t{1} << K); ++corner) {
        for (size_t k = 0; k < K; ++k) at[k] = natpy_ck(((corner >> k) & 1u) != 0 ? stop[k] - 1 : lo[k]);
        if (!natpy_index_ok(len, f(static_cast<const natpy_ck*>(at)))) return false;
    }
    return true;
}

// A hoisted array's element of C type `C` (the array's typecode), read and written through its raw storage.
// memcpy keeps the access well defined on the byte storage; compilers lower it to one load or store.
template <class C>
inline C natpy_raw_load(const uint8_t* base, int64_t i) {
    C v;
    std::memcpy(&v, base + static_cast<size_t>(i) * sizeof(C), sizeof(C));
    return v;
}
template <class C>
inline void natpy_raw_store(uint8_t* base, int64_t i, C v) {
    std::memcpy(base + static_cast<size_t>(i) * sizeof(C), &v, sizeof(C));
}

}  // namespace NatPy::rt
