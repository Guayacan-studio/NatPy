#pragma once

// Shared RNG primitive backing `random.py`'s module-level convenience
// functions (05-stdlib/modules.md `random` row) and `uuid.py`'s `uuid4()`,
// plus the per-instance engine backing `random.py`'s `Random` class.
//
// ---------------------------------------------------------------------
// Bit-compatibility with CPython
// ---------------------------------------------------------------------
// The core is a bit-for-bit port of CPython's `Modules/_randommodule.c`
// (against `https://github.com/python/cpython` tag `v3.14.6`):
//
//   - `MT19937State` / `mt19937_genrand_uint32` == `_randommodule.c`'s
//     `RandomObject.state[624]`/`index` and `genrand_uint32()` verbatim
//     (same recurrence, same tempering constants 0x9d2c5680/0xefc60000,
//     same N=624/M=397/MATRIX_A/UPPER_MASK/LOWER_MASK). This *is* fully
//     bit-reproducible -- there is no approximation here.
//   - `mt19937_init_genrand`/`mt19937_init_by_array` == `init_genrand`/
//     `init_by_array` verbatim (the seeding algorithm CPython's
//     `Random.seed(int)` funnels into -- not a naive single-`uint32_t`
//     `init_genrand` call).
//   - `mt19937_random_double` == `random_random_impl`'s exact top-53-bit
//     double construction: `(genrand_uint32()>>5) * 2**26 + (genrand_uint32()
//     >>6)`, scaled by `1/2**53`. Also fully bit-reproducible.
//   - `mt19937_getrandbits` == `_random_Random_getrandbits_impl`'s exact
//     little-endian word-packing algorithm (`k<=32` fast path returns
//     `genrand_uint32()>>(32-k)` directly; `k>32` draws `ceil(k/32)` words
//     least-significant-word-first, masking the final word's excess bits).
//
// Where this necessarily stops short of CPython's *arbitrary-precision* int
// seed:
//
//   - CPython's `_random.Random.seed(n)` (`_randommodule.c`'s `random_seed`)
//     takes `abs(n)` for an arbitrary-precision Python `int`, splits it into
//     32-bit little-endian words of exactly the length needed to hold its
//     magnitude (`keyused = bits==0 ? 1 : (bits-1)/32+1`), and feeds that
//     word array to `init_by_array`. NatPy's `int` is a fixed `int64_t`, so
//     `mt19937_seed_int64` below reproduces that *exact same* algorithm but
//     only over the `int64_t` domain: magnitude computed via unsigned
//     two's-complement negation (safe for `INT64_MIN`, whose magnitude is
//     2**63 and doesn't fit back into `int64_t`), split into 1 or 2 32-bit
//     words. This is bit-for-bit identical to CPython's real seeding for
//     *every* seed value that fits in a signed or unsigned 64-bit int (i.e.
//     virtually all real-world seed usage) -- it only diverges for Python
//     `int` seeds whose magnitude needs a 3rd 32-bit word or more (>= 2**64),
//     which NatPy's `int` cannot represent as a seed argument in the first
//     place -- a direct consequence of NatPy having no bigint type.
//   - `random.seed(None)`/unseeded construction is nondeterministic
//     (`std::random_device`, not `os.urandom`+time+pid like CPython's
//     fallback); there is no seed value to compare in that path.
//
// Net result: `random()`, `getrandbits(k)` for `k` in NatPy's supported
// `[0, 63]` range, and every higher-level algorithm layered on top in
// `random.py` (`_randbelow`, `randrange`, `randint`, `choice`, `shuffle`,
// `sample`, `choices`, `gauss`) that calls down to these primitives in
// CPython's exact call order produces CPython's exact stream for any
// `int` seed -- see `docs/05-stdlib/modules.md`'s `random` row and
// `random.py`'s own module docstring for the full per-method accounting.
//
// NatPy has no threading model, so bare engines with no locking are
// acceptable; do not add threading primitives here speculatively.

#include <cstdint>
#include <cstddef>
#include <random>

#include "export.h"

namespace NatPy {
namespace rt {

// ---------------------------------------------------------------------
// CPython-exact MT19937 core (port of `_randommodule.c`, CPython 3.14.6).
// ---------------------------------------------------------------------

struct MT19937State {
    static constexpr int kN = 624;
    uint32_t mt[kN];
    int index = kN + 1; // matches CPython's `self->index` sentinel pre-seed
};

// Verbatim `init_genrand(self, s)`: single-`uint32_t` seed spreader. Not
// called directly by any seed path below (CPython's own `Random.seed(int)`
// never calls this alone either) -- it's the internal bootstrap
// `init_by_array` always starts from (seeding with the magic constant
// 19650218U), kept as its own function to mirror the original source
// structure exactly.
inline void mt19937_init_genrand(MT19937State& st, uint32_t s) {
    st.mt[0] = s;
    for (int mti = 1; mti < MT19937State::kN; ++mti) {
        st.mt[mti] = 1812433253U * (st.mt[mti - 1] ^ (st.mt[mti - 1] >> 30)) + static_cast<uint32_t>(mti);
    }
    st.index = MT19937State::kN;
}

// Verbatim `init_by_array(self, init_key, key_length)`.
inline void mt19937_init_by_array(MT19937State& st, const uint32_t* init_key, size_t key_length) {
    mt19937_init_genrand(st, 19650218U);
    size_t i = 1, j = 0;
    size_t k = (static_cast<size_t>(MT19937State::kN) > key_length) ? static_cast<size_t>(MT19937State::kN) : key_length;
    for (; k; k--) {
        st.mt[i] = (st.mt[i] ^ ((st.mt[i - 1] ^ (st.mt[i - 1] >> 30)) * 1664525U)) + init_key[j] + static_cast<uint32_t>(j);
        i++; j++;
        if (i >= static_cast<size_t>(MT19937State::kN)) { st.mt[0] = st.mt[MT19937State::kN - 1]; i = 1; }
        if (j >= key_length) j = 0;
    }
    for (k = MT19937State::kN - 1; k; k--) {
        st.mt[i] = (st.mt[i] ^ ((st.mt[i - 1] ^ (st.mt[i - 1] >> 30)) * 1566083941U)) - static_cast<uint32_t>(i);
        i++;
        if (i >= static_cast<size_t>(MT19937State::kN)) { st.mt[0] = st.mt[MT19937State::kN - 1]; i = 1; }
    }
    st.mt[0] = 0x80000000U;
}

// Verbatim `genrand_uint32(self)`.
inline uint32_t mt19937_genrand_uint32(MT19937State& st) {
    constexpr int N = MT19937State::kN;
    constexpr int M = 397;
    constexpr uint32_t MATRIX_A = 0x9908b0dfU;
    constexpr uint32_t UPPER_MASK = 0x80000000U;
    constexpr uint32_t LOWER_MASK = 0x7fffffffU;
    const uint32_t mag01[2] = {0x0U, MATRIX_A};

    uint32_t y;
    uint32_t* mt = st.mt;
    if (st.index >= N) {
        int kk;
        for (kk = 0; kk < N - M; kk++) {
            y = (mt[kk] & UPPER_MASK) | (mt[kk + 1] & LOWER_MASK);
            mt[kk] = mt[kk + M] ^ (y >> 1) ^ mag01[y & 0x1U];
        }
        for (; kk < N - 1; kk++) {
            y = (mt[kk] & UPPER_MASK) | (mt[kk + 1] & LOWER_MASK);
            mt[kk] = mt[kk + (M - N)] ^ (y >> 1) ^ mag01[y & 0x1U];
        }
        y = (mt[N - 1] & UPPER_MASK) | (mt[0] & LOWER_MASK);
        mt[N - 1] = mt[M - 1] ^ (y >> 1) ^ mag01[y & 0x1U];
        st.index = 0;
    }

    y = mt[st.index++];
    y ^= (y >> 11);
    y ^= (y << 7) & 0x9d2c5680U;
    y ^= (y << 15) & 0xefc60000U;
    y ^= (y >> 18);
    return y;
}

// Seeds `st` deterministically from an `int64_t`, reproducing CPython's real
// `random_seed()` integer path (see this header's top-of-file feasibility
// note) for the full `int64_t` domain: magnitude split into 1 or 2
// little-endian 32-bit words, fed to `init_by_array`.
inline void mt19937_seed_int64(MT19937State& st, int64_t seed) {
    uint64_t ua = static_cast<uint64_t>(seed);
    uint64_t mag = (seed < 0) ? (~ua + 1ULL) : ua; // magnitude, safe for INT64_MIN

    int bits = 0;
    {
        uint64_t t = mag;
        while (t) { bits++; t >>= 1; }
    }
    size_t keyused = (bits == 0) ? 1 : static_cast<size_t>((bits - 1) / 32 + 1);

    uint32_t key[2];
    key[0] = static_cast<uint32_t>(mag & 0xffffffffULL);
    key[1] = static_cast<uint32_t>(mag >> 32);

    mt19937_init_by_array(st, key, keyused);
}

// Seeds `st` nondeterministically. Structurally mirrors CPython's own
// `random_seed_urandom` (fill a full N-word key from an OS entropy source,
// feed it to `init_by_array`) but draws from `std::random_device` rather
// than `os.urandom` -- there is no seed value to match here, so exact
// reproduction is not a meaningful goal (see this header's top-of-file
// note).
inline void mt19937_seed_urandom(MT19937State& st) {
    std::random_device rd;
    uint32_t key[MT19937State::kN];
    for (int i = 0; i < MT19937State::kN; ++i) {
        key[i] = static_cast<uint32_t>(rd());
    }
    mt19937_init_by_array(st, key, MT19937State::kN);
}

// Verbatim `random_random_impl`'s 53-bit double construction.
inline double mt19937_random_double(MT19937State& st) {
    uint32_t a = mt19937_genrand_uint32(st) >> 5;
    uint32_t b = mt19937_genrand_uint32(st) >> 6;
    return (a * 67108864.0 + b) * (1.0 / 9007199254740992.0);
}

// Verbatim `_random_Random_getrandbits_impl`'s little-endian word-packing
// algorithm, restricted to `k` in `[0, 63]` (NatPy `int` is a signed 64-bit
// `int64_t`; a full 64-bit draw could set the sign bit -- see `random.py`'s
// module docstring for the caller-facing `ValueError` boundary this backs).
// For `k` in this range, `ceil(k/32)` is always 1 or 2, matching CPython's
// own per-word loop exactly (including the final word's excess-bit mask).
inline int64_t mt19937_getrandbits(MT19937State& st, int k) {
    if (k <= 0) return 0;
    int words = (k - 1) / 32 + 1; // 1 or 2 for k in [1, 63]
    uint32_t warr[2] = {0, 0};
    int kk = k;
    for (int i = 0; i < words; ++i, kk -= 32) {
        uint32_t r = mt19937_genrand_uint32(st);
        if (kk < 32) r >>= (32 - kk);
        warr[i] = r;
    }
    uint64_t val = static_cast<uint64_t>(warr[0]);
    if (words > 1) val |= (static_cast<uint64_t>(warr[1]) << 32);
    return static_cast<int64_t>(val);
}

// ---------------------------------------------------------------------
// Layer 1: global engine backing the module-level free functions and
// `uuid.py`'s `uuid4()`. `uuid4()` has no seed concept (see uuid.py's own
// docstring) so bit-compatibility is not a goal for this layer's raw-bits
// primitive -- it only needs to keep working, unmodified in signature.
// ---------------------------------------------------------------------

inline uint64_t natpy_rt_random_device_seed() {
    std::random_device rd;
    uint64_t hi = static_cast<uint64_t>(rd());
    uint64_t lo = static_cast<uint64_t>(rd());
    return (hi << 32) ^ lo;
}

namespace natpy_rt_detail {

// The `random` module's global engine, seeded from the OS on first use; defined by the `builtins` owner.
NATPY_RT_API MT19937State& natpy_rt_random_engine();

} // namespace natpy_rt_detail

// Reseeds the global engine deterministically. Backs `random.seed(n)`; also
// usable directly by tests that need a reproducible stream.
inline void natpy_rt_random_seed(uint64_t seed) {
    mt19937_seed_int64(natpy_rt_detail::natpy_rt_random_engine(), static_cast<int64_t>(seed));
}

// Raw 64 bits from the global engine (two 32-bit draws) -- backs
// `uuid.py`'s 128-bit `uuid4()`.
inline uint64_t natpy_rt_random_u64() {
    MT19937State& engine = natpy_rt_detail::natpy_rt_random_engine();
    uint64_t hi = mt19937_genrand_uint32(engine);
    uint64_t lo = mt19937_genrand_uint32(engine);
    return (hi << 32) | lo;
}

// Uniform double in [0, 1) -- backs `random.random()`.
inline double natpy_rt_random_double() {
    return mt19937_random_double(natpy_rt_detail::natpy_rt_random_engine());
}

// ---------------------------------------------------------------------
// Layer 2: per-instance engine, backing `random.py`'s `Random` class.
// Every function takes the instance's own `MT19937State&` (its raw
// `this->_engine` field) rather than reaching for the layer-1 global --
// this is what gives two `Random` instances independent streams.
// ---------------------------------------------------------------------

inline void natpy_rt_random_instance_seed(MT19937State& engine, int64_t seed) {
    mt19937_seed_int64(engine, seed);
}

inline void natpy_rt_random_instance_seed_random(MT19937State& engine) {
    mt19937_seed_urandom(engine);
}

inline double natpy_rt_random_instance_double(MT19937State& engine) {
    return mt19937_random_double(engine);
}

// Backs `Random.getrandbits`/`.randbytes`'s raw draw. `k` must already be
// validated to `[0, 63]` by the caller (`random.py`'s `getrandbits`).
inline int64_t natpy_rt_random_instance_getrandbits(MT19937State& engine, int64_t k) {
    return mt19937_getrandbits(engine, static_cast<int>(k));
}

} // namespace rt
} // namespace NatPy
