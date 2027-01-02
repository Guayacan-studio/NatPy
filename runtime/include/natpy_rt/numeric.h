#pragma once

// hash()/id()/abs()/round()/pow() (05-stdlib/builtins.md §4: a small,
// bounded set of compiler-recognized intrinsics, in the same spirit as
// today's len/isinstance/print/str/repr). checker.cpp/emit_source.cpp
// recognize these by literal name; this header is the actual leaf C++.
//
// KNOWN GAPS:
//   - natpy_hash reuses PythonHasher's existing identity/content dispatch
//     (collections.h) verbatim -- it does not add a "this type isn't
//     hashable" check (e.g. hashing a `list` succeeds by pointer identity
//     here, where CPython raises TypeError), matching the same latent gap
//     PythonHasher already has for dict/set keys today.
//   - a float with a fraction hashes through std::hash<double>, not CPython's own
//     modular-arithmetic float hash algorithm -- exact values will not
//     match CPython's (CPython string hashing is itself randomized per
//     process by default, so exact cross-run hash values were never a
//     meaningful differential-test target to begin with; only
//     hash-consistency properties are).

#include <cctype>
#include <charconv>
#include <clocale>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <optional>
#include <string>
#include <string_view>
#include <tuple>
#include <type_traits>
#include <utility>

#if defined(__APPLE__)
#include <xlocale.h>
#endif

#include "collections.h"
#include "exceptions.h"
#include "unicode.h"

namespace NatPy {
namespace rt {

template <typename T>
int64_t natpy_hash(const T& v) {
    return static_cast<int64_t>(PythonHasher{}(v));
}

// id(x): the address of the object `x` refers to, so it is unique among live objects and stable for
// this one's lifetime (neither holds once the object is freed or collected -- an address is reused).
// `object` is a virtual base of every reference class, so the address is the same whichever base,
// interface or `object` handle the object is reached through. `None` is one fixed address, the `builtins` owner's.
NATPY_RT_API const void* natpy_none_identity() noexcept;

template <typename T>
int64_t natpy_id(T* p) noexcept {
    if (p == nullptr) return static_cast<int64_t>(reinterpret_cast<std::intptr_t>(natpy_none_identity()));
    if constexpr (std::is_base_of_v<object, std::remove_const_t<T>>) {
        return static_cast<int64_t>(reinterpret_cast<std::intptr_t>(static_cast<const object*>(p)));
    } else {
        return static_cast<int64_t>(reinterpret_cast<std::intptr_t>(p));
    }
}

template <typename T>
int64_t natpy_id(const Ref<T>& r) noexcept {
    return natpy_id(r.operator->());
}

template <typename T>
int64_t natpy_id(const NullableRef<T>& r) noexcept {
    return natpy_id(r.operator->());
}

constexpr int64_t natpy_abs(int64_t x) { return x < 0 ? -x : x; }
inline double natpy_abs(double x) { return std::fabs(x); }
// Native integer arithmetic in T, wrapping modulo 2**bits on overflow (primitives.md §2.6):
// computed in uint64_t, where it is defined, and narrowed back.
template <typename T>
    requires std::is_integral_v<T> && (!std::is_same_v<T, bool>)
constexpr T natpy_native_wrap_add(T a, T b) {
    return static_cast<T>(static_cast<uint64_t>(a) + static_cast<uint64_t>(b));
}

template <typename T>
    requires std::is_integral_v<T> && (!std::is_same_v<T, bool>)
constexpr T natpy_native_wrap_sub(T a, T b) {
    return static_cast<T>(static_cast<uint64_t>(a) - static_cast<uint64_t>(b));
}

template <typename T>
    requires std::is_integral_v<T> && (!std::is_same_v<T, bool>)
constexpr T natpy_native_wrap_mul(T a, T b) {
    return static_cast<T>(static_cast<uint64_t>(a) * static_cast<uint64_t>(b));
}

template <typename T>
    requires std::is_integral_v<T> && (!std::is_same_v<T, bool>)
constexpr T natpy_native_wrap_neg(T a) {
    return static_cast<T>(0 - static_cast<uint64_t>(a));
}

// `a << n` / `a >> n` in T: a negative count raises ValueError as in Python; a count of T's width
// or more shifts every bit out (0, or -1 for `>>` of a negative value) instead of being undefined.
template <typename T, typename N>
    requires std::is_integral_v<T> && std::is_integral_v<N>
T natpy_native_shl(T a, N n) {
    if constexpr (std::is_signed_v<N>) {
        if (n < 0) natpy_throw_value_error("negative shift count");
    }
    if (static_cast<uint64_t>(n) >= sizeof(T) * 8) return T(0);
    return static_cast<T>(static_cast<std::make_unsigned_t<T>>(a) << n);
}

template <typename T, typename N>
    requires std::is_integral_v<T> && std::is_integral_v<N>
T natpy_native_shr(T a, N n) {
    if constexpr (std::is_signed_v<N>) {
        if (n < 0) natpy_throw_value_error("negative shift count");
    }
    if (static_cast<uint64_t>(n) >= sizeof(T) * 8) {
        if constexpr (std::is_signed_v<T>) return a < 0 ? T(-1) : T(0);
        else return T(0);
    }
    return static_cast<T>(a >> n);
}

// abs() of a native (`cython.*`) scalar, in its promoted type; a signed minimum wraps to itself.
template <typename T>
    requires std::is_arithmetic_v<T>
auto natpy_native_abs(T x) {
    if constexpr (std::is_floating_point_v<T>) {
        return std::fabs(x);
    } else {
        using P = decltype(+x);
        P v = x;
        if constexpr (std::is_unsigned_v<P>) return v;
        else return v < 0 ? natpy_native_wrap_neg(v) : v;
    }
}

// An arithmetic operator on operands of any types (a native integer in a native or generic
// expression), in the C++ type it computes in -- its operands' promotions and usual arithmetic
// conversions, deduced here so codegen never names a narrower one. Two integers wrap (above); any
// other operands are the plain operator, whose right one is boxed where the class's dunder takes an `object`.
template <typename A, typename B>
using natpy_arith_t = std::common_type_t<decltype(+std::declval<A>()), decltype(+std::declval<B>())>;

template <typename A, typename B>
constexpr bool natpy_both_integers_v = std::is_integral_v<A> && std::is_integral_v<B> &&
                                       !std::is_same_v<A, bool> && !std::is_same_v<B, bool>;

template <typename A, typename B>
constexpr auto natpy_arith_add(const A& a, const B& b) {
    if constexpr (natpy_both_integers_v<A, B>) return natpy_native_wrap_add<natpy_arith_t<A, B>>(a, b);
    else if constexpr (requires { a + b; }) return a + b;
    else return a + natpy_box(b);
}

template <typename A, typename B>
constexpr auto natpy_arith_sub(const A& a, const B& b) {
    if constexpr (natpy_both_integers_v<A, B>) return natpy_native_wrap_sub<natpy_arith_t<A, B>>(a, b);
    else if constexpr (requires { a - b; }) return a - b;
    else return a - natpy_box(b);
}

template <typename A, typename B>
constexpr auto natpy_arith_mul(const A& a, const B& b) {
    if constexpr (natpy_both_integers_v<A, B>) return natpy_native_wrap_mul<natpy_arith_t<A, B>>(a, b);
    else if constexpr (requires { a * b; }) return a * b;
    else return a * natpy_box(b);
}

template <typename A>
constexpr auto natpy_arith_neg(const A& a) {
    if constexpr (std::is_integral_v<A> && !std::is_same_v<A, bool>) return natpy_native_wrap_neg<decltype(+a)>(a);
    else return -a;
}

template <typename A, typename N>
auto natpy_arith_shl(A a, N n) { return natpy_native_shl<decltype(+a)>(a, n); }

template <typename A, typename N>
auto natpy_arith_shr(A a, N n) { return natpy_native_shr<decltype(+a)>(a, n); }

// A Python `int` shift operand (primitives.md §4.1): `natpy_py_int_shift{a} << n` wraps and saturates like
// natpy_native_shl/shr. An overloaded operator rather than a function, so `a` is still evaluated before
// `n` (C++17 sequences both operands of `<<`/`>>`, overloaded or not).
struct natpy_py_int_shift {
    int64_t value;
};
inline int64_t operator<<(natpy_py_int_shift a, int64_t n) { return natpy_native_shl<int64_t>(a.value, n); }
inline int64_t operator>>(natpy_py_int_shift a, int64_t n) { return natpy_native_shr<int64_t>(a.value, n); }

// A native integer as a sequence index: an unsigned value past int64_t raises IndexError as
// CPython does for an index that does not fit a C ssize_t.
template <typename T>
    requires std::is_integral_v<T>
int64_t natpy_native_index(T i) {
    if constexpr (std::is_unsigned_v<T> && sizeof(T) >= sizeof(int64_t)) {
        if (i > static_cast<T>(INT64_MAX)) natpy_throw_index_error("cannot fit 'int' into an index-sized integer");
    }
    return static_cast<int64_t>(i);
}

// Python 3's round(x) with no ndigits: round-half-to-even ("banker's
// rounding"), always returning int -- unlike C++'s std::round/std::nearbyint
// (round-half-away-from-zero), this must be spelled out explicitly to match
// CPython's documented behavior exactly.
// `int(x)` of a Python `float`: truncation toward zero, raising where CPython does (NaN, an infinity) and
// past int64_t's range, where C++'s own conversion is undefined (primitives.md §4.1).
// natpy_throw_overflow_error raises the stdlib-layer `builtins.OverflowError` (emit_runtime_owner.cpp).
[[noreturn]] NATPY_RT_API void natpy_throw_overflow_error(const std::string& msg);
inline int64_t natpy_float_to_int(double x) {
    if (std::isnan(x)) natpy_throw_value_error("cannot convert float NaN to integer");
    if (std::isinf(x)) natpy_throw_overflow_error("cannot convert float infinity to integer");
    // [-2**63, 2**63): both bounds are exact doubles.
    if (!(x >= -9223372036854775808.0 && x < 9223372036854775808.0)) {
        natpy_throw_overflow_error("float too large to convert to a 64-bit int");
    }
    return static_cast<int64_t>(x);
}

inline int64_t natpy_round_half_even(double x) {
    if (!std::isfinite(x) || !(x >= -9223372036854775808.0 && x < 9223372036854775808.0)) {
        (void)natpy_float_to_int(x);  // raises with CPython's message
    }
    double floor_val = std::floor(x);
    double diff = x - floor_val;
    int64_t floor_i = static_cast<int64_t>(floor_val);
    if (diff < 0.5) return floor_i;
    if (diff > 0.5) return floor_i + 1;
    return (floor_i % 2 == 0) ? floor_i : floor_i + 1;  // exactly .5 -> round to even
}
constexpr int64_t natpy_round_half_even(int64_t x) { return x; }
constexpr int64_t natpy_round_half_even(bool x) { return x ? 1 : 0; }

// round(int, ndigits): unchanged for ndigits >= 0, else exact half-even rounding to a multiple of
// 10**-ndigits (CPython's `int.__round__`).
inline int64_t natpy_round_ndigits(int64_t x, int64_t ndigits) {
    if (ndigits >= 0) return x;
    if (ndigits < -18) return 0;
    int64_t p = 1;
    for (int64_t i = 0; i < -ndigits; ++i) p *= 10;
    int64_t q = x / p;
    int64_t r = x % p;
    if (r < 0) {
        r += p;
        --q;
    }
    if (r > p - r || (r == p - r && (q % 2 != 0))) ++q;
    return q * p;
}

// round(float, ndigits): the double nearest the exact decimal rounding of `x` to `ndigits` places,
// ties to even on the exact binary value -- what CPython's dtoa-based `float.__round__` computes,
// here through the correctly rounding `%.*f`/`strtod` pair.
inline double natpy_round_ndigits(double x, int64_t ndigits) {
    if (!std::isfinite(x) || x == 0.0) return x;
    if (ndigits > 323) return x;
    if (ndigits < -308) return std::copysign(0.0, x);
    if (ndigits >= 0) {
        char buf[400];
        std::snprintf(buf, sizeof(buf), "%.*f", static_cast<int>(ndigits), x);
        return std::strtod(buf, nullptr);
    }
    double p = std::pow(10.0, static_cast<double>(-ndigits));
    double y = std::nearbyint(x / p) * p;  // current rounding mode: to-nearest-even
    if (!std::isfinite(y)) natpy_throw_overflow_error("rounded value too large to represent");
    return y == 0.0 ? std::copysign(0.0, x) : y;
}

// `a + b`, `a - b`, `a * b` and `-a` on Python ints: modulo 2**64 like a native integer, never undefined
// (primitives.md §4.1). Forced inline, so that an unoptimized build pays no call.
NATPY_RT_FORCE_INLINE constexpr int64_t natpy_iadd(int64_t a, int64_t b) {
    return static_cast<int64_t>(static_cast<uint64_t>(a) + static_cast<uint64_t>(b));
}
NATPY_RT_FORCE_INLINE constexpr int64_t natpy_isub(int64_t a, int64_t b) {
    return static_cast<int64_t>(static_cast<uint64_t>(a) - static_cast<uint64_t>(b));
}
NATPY_RT_FORCE_INLINE constexpr int64_t natpy_imul(int64_t a, int64_t b) {
    return static_cast<int64_t>(static_cast<uint64_t>(a) * static_cast<uint64_t>(b));
}
NATPY_RT_FORCE_INLINE constexpr int64_t natpy_ineg(int64_t a) {
    return static_cast<int64_t>(0 - static_cast<uint64_t>(a));
}

// `max(a, b)` / `min(a, b)`: the first of two equal ones, as Python keeps it.
template <typename T>
constexpr T natpy_max(T a, T b) {
    return a < b ? b : a;
}
template <typename T>
constexpr T natpy_min(T a, T b) {
    return b < a ? b : a;
}

// `x in (a, b, ...)` over literals of `x`'s own type.
template <typename T, typename... Literals>
constexpr bool natpy_is_one_of(const T& x, const Literals&... literals) {
    return (static_cast<bool>(x == literals) || ...);
}

// `len(x)` of a builtin container or a `str`.
template <typename Handle>
NATPY_RT_FORCE_INLINE int64_t natpy_len(const Handle& x) {
    return static_cast<int64_t>(x->len());
}

// Raises the stdlib-layer `builtins.ZeroDivisionError`, which this header can't name: `builtins` defines it
// (emit_runtime_owner.cpp).
[[noreturn]] NATPY_RT_API void natpy_throw_zero_division(const char* message = "division by zero");

// Python's `a // b` for signed 64-bit integers: exact integer floor
// division (rounds toward negative infinity). NOT `std::floor(a / b)` on
// doubles -- that cast is lossy for |operand| >= 2**53 and disagrees with
// the exact integer `%` lowering. Sign correction mirrors `natpy_imod`:
// adjust the truncating quotient down by one when the remainder is nonzero
// and its sign differs from the divisor's.
inline int64_t natpy_ifloordiv(int64_t a, int64_t b) {
    if (b == 0) natpy_throw_zero_division();
    // The one quotient past int64_t, INT64_MIN // -1 (C++ UB, a trap on x86).
    if (b == -1 && a == INT64_MIN) natpy_throw_overflow_error("integer division result too large for a 64-bit int");
    int64_t q = a / b;
    int64_t r = a % b;
    if (r != 0 && ((r < 0) != (b < 0))) --q;
    return q;
}

// CPython's float floor division (floatobject.c's float_divmod): derived from the exact `fmod`
// remainder rather than `floor(a / b)`, whose rounded quotient disagrees near integers
// (`1.0 // 0.1 == 9.0`, where `floor(1.0 / 0.1)` is 10).
inline double natpy_ffloordiv(double a, double b) {
    if (b == 0.0) natpy_throw_zero_division();
    double mod = std::fmod(a, b);
    double div = (a - mod) / b;
    if (mod != 0.0 && ((b < 0.0) != (mod < 0.0))) div -= 1.0;
    if (div == 0.0) return std::copysign(0.0, a / b);
    double floordiv = std::floor(div);
    if (div - floordiv > 0.5) floordiv += 1.0;
    return floordiv;
}

inline double natpy_truediv(double a, double b) {
    if (b == 0.0) natpy_throw_zero_division();
    return a / b;
}

// The double nearest `a / b` where an operand is no exact double: a quotient of at least 55 bits, the last one set
// when a remainder is left, rounds as the exact one does.
inline double natpy_wide_truediv(int64_t a, int64_t b) {
    const uint64_t divisor = b < 0 ? 0 - static_cast<uint64_t>(b) : static_cast<uint64_t>(b);
    const uint64_t dividend = a < 0 ? 0 - static_cast<uint64_t>(a) : static_cast<uint64_t>(a);
    if (dividend == 0) return b < 0 ? -0.0 : 0.0;
    uint64_t quotient = dividend / divisor;
    uint64_t rest = dividend % divisor;
    int exponent = 0;
    while (quotient < (uint64_t{1} << 55)) {
        const bool carries = rest >= divisor - rest;  // 2 * rest >= divisor, which may not fit
        quotient = quotient << 1 | (carries ? 1 : 0);
        rest = carries ? rest - (divisor - rest) : rest << 1;
        --exponent;
    }
    if (rest != 0) quotient |= 1;
    const double magnitude = std::ldexp(static_cast<double>(quotient), exponent);
    return (a < 0) != (b < 0) ? -magnitude : magnitude;
}

// `a / b` of two Python ints.
inline double natpy_truediv(int64_t a, int64_t b) {
    if (b == 0) natpy_throw_zero_division();
    constexpr uint64_t kExact = uint64_t{1} << 53;  // every int from -2**53 to 2**53 is a double
    const auto exact = [](int64_t x) { return static_cast<uint64_t>(x) + kExact <= 2 * kExact; };
    if (exact(a) && exact(b)) return static_cast<double>(a) / static_cast<double>(b);
    return natpy_wide_truediv(a, b);
}

// Python's `%` takes the divisor's sign (C++'s takes the dividend's): `-7 % 3 == 2`.
inline int64_t natpy_imod(int64_t a, int64_t b) {
    if (b == 0) natpy_throw_zero_division();
    if (b == -1) return 0;  // INT64_MIN % -1 is C++ UB (a trap on x86); every other x % -1 is 0 too
    int64_t m = a % b;
    if (m != 0 && ((m < 0) != (b < 0))) m += b;
    return m;
}

inline double natpy_fmod(double a, double b) {
    if (b == 0.0) natpy_throw_zero_division();
    double m = std::fmod(a, b);
    if (m != 0.0) {
        if ((m < 0.0) != (b < 0.0)) m += b;
    } else {
        m = std::copysign(0.0, b);  // CPython: a zero remainder takes the divisor's sign
    }
    return m;
}

// `a * b` on int64_t into `*out`, which is unspecified when the answer is that it overflows. Only MSVC, which has no
// builtin for it, needs the division.
inline bool natpy_mul_overflows(int64_t a, int64_t b, int64_t* out) noexcept {
#if defined(__GNUC__) || defined(__clang__)
    return __builtin_mul_overflow(a, b, out);
#else
    if (a == 0 || b == 0) {
        *out = 0;
        return false;
    }
    const int64_t r = static_cast<int64_t>(static_cast<uint64_t>(a) * static_cast<uint64_t>(b));
    if ((a == -1 && b == INT64_MIN) || (b == -1 && a == INT64_MIN) || r / b != a) return true;
    *out = r;
    return false;
#endif
}

// Python `int ** int` on 64-bit ints (operators-dunders.md §5): exact by squaring. A result past
// int64_t raises OverflowError; a negative exponent raises ValueError -- CPython's float result has
// no place in an `int`-typed expression (a negative *literal* exponent types the expression `float`
// instead, and never reaches here).
inline int64_t natpy_int_pow(int64_t base, int64_t exp) {
    if (exp < 0) {
        if (base == 0) natpy_throw_zero_division("zero to a negative power");
        natpy_throw_value_error("int ** int with a negative exponent has a float result; write a float base (2.0 ** n)");
    }
    int64_t result = 1;
    int64_t b = base;
    while (true) {
        if ((exp & 1) != 0 && natpy_mul_overflows(result, b, &result)) {
            natpy_throw_overflow_error("int ** int result too large for a 64-bit int");
        }
        exp >>= 1;
        if (exp == 0) break;
        if (natpy_mul_overflows(b, b, &b)) {
            // A higher exponent bit remains, so this square is a factor of the result.
            natpy_throw_overflow_error("int ** int result too large for a 64-bit int");
        }
    }
    return result;
}

// `base ** Exp` for a small exponent written in the program.
template <int Exp>
inline int64_t natpy_int_power(int64_t base) {
    int64_t result = base;
    for (int i = 1; i < Exp; ++i) {
        if (natpy_mul_overflows(result, base, &result)) {
            natpy_throw_overflow_error("int ** int result too large for a 64-bit int");
        }
    }
    return result;
}

namespace detail {
// (x * y) % m without a 128-bit type, for x, y < m (portable to MSVC).
inline uint64_t mulmod_u64(uint64_t x, uint64_t y, uint64_t m) noexcept {
    uint64_t r = 0;
    while (y > 0) {
        if ((y & 1u) != 0) r = (r >= m - x) ? r - (m - x) : r + x;  // (r + x) % m without overflow
        x = (x >= m - x) ? x - (m - x) : x + x;                       // (2x) % m
        y >>= 1;
    }
    return r;
}
inline uint64_t submod_u64(uint64_t a, uint64_t b, uint64_t m) noexcept { return a >= b ? a - b : a + (m - b); }
}  // namespace detail

// Python `pow(base, exp, mod)` on 64-bit ints: the result takes `mod`'s sign as in CPython, and a
// negative exponent goes through the modular inverse (CPython 3.8+).
inline int64_t natpy_int_pow_mod(int64_t base, int64_t exp, int64_t mod) {
    if (mod == 0) natpy_throw_value_error("pow() 3rd argument cannot be 0");
    const bool neg_mod = mod < 0;
    // |mod| as unsigned, so INT64_MIN's magnitude is representable.
    const uint64_t m = neg_mod ? (~static_cast<uint64_t>(mod) + 1u) : static_cast<uint64_t>(mod);
    if (m == 1) return 0;
    const uint64_t base_mag = base < 0 ? (~static_cast<uint64_t>(base) + 1u) : static_cast<uint64_t>(base);
    uint64_t b = base_mag % m;
    if (base < 0 && b != 0) b = m - b;
    if (exp < 0) {
        // Extended Euclid on (b, m), the Bezout coefficient of b kept reduced mod m.
        uint64_t old_r = b, r = m, old_s = 1, s = 0;
        while (r != 0) {
            const uint64_t q = old_r / r;
            uint64_t t = old_r - q * r;
            old_r = r;
            r = t;
            t = detail::submod_u64(old_s, detail::mulmod_u64(q % m, s, m), m);
            old_s = s;
            s = t;
        }
        if (old_r != 1) natpy_throw_value_error("base is not invertible for the given modulus");
        b = old_s;
    }
    uint64_t e = exp < 0 ? (~static_cast<uint64_t>(exp) + 1u) : static_cast<uint64_t>(exp);
    uint64_t result = 1;
    while (e > 0) {
        if ((e & 1u) != 0) result = detail::mulmod_u64(result, b, m);
        b = detail::mulmod_u64(b, b, m);
        e >>= 1;
    }
    if (neg_mod && result != 0) return static_cast<int64_t>(result - m);  // in (mod, 0)
    return static_cast<int64_t>(result);
}

// Python `float ** float` (and a mixed int/float power): `math.pow`'s error rules where C++'s pow
// returns a non-number -- `0.0 ** -1` raises ZeroDivisionError, a finite overflow OverflowError, and a
// negative base with a non-integral exponent ValueError (CPython returns a complex number there,
// which a `float` expression cannot hold).
inline double natpy_float_pow(double base, double exp) {
    if (base == 0.0 && exp < 0.0 && std::isfinite(exp)) {
        natpy_throw_zero_division("zero to a negative power");
    }
    if (base < 0.0 && std::isfinite(base) && std::isfinite(exp) && std::floor(exp) != exp) {
        natpy_throw_value_error("negative number cannot be raised to a fractional power");
    }
    double r = std::pow(base, exp);
    if (std::isinf(r) && std::isfinite(base) && std::isfinite(exp)) {
        natpy_throw_overflow_error("(34, 'Result too large')");
    }
    return r;
}

// `//` and `%` on native floating operands (`cython.float`/`cython.double`): Python's signs,
// computed in T and IEEE on a zero divisor like native `/` (primitives.md §2.1).
template <typename T>
    requires std::is_floating_point_v<T>
T natpy_native_ffloordiv(T a, T b) {
    return std::floor(a / b);
}

template <typename T>
    requires std::is_floating_point_v<T>
T natpy_native_fmod(T a, T b) {
    T m = std::fmod(a, b);
    if (m != T(0) && ((m < T(0)) != (b < T(0)))) m += b;
    return m;
}

// `//`, `%` and `**` on native integers (primitives.md §2.1): Python's floor semantics, in T's own
// width -- an unsigned 64-bit value never passes through int64_t.
template <typename T>
    requires std::is_integral_v<T> && (!std::is_same_v<T, bool>)
T natpy_native_ifloordiv(T a, T b) {
    if constexpr (std::is_unsigned_v<T>) {
        if (b == 0) natpy_throw_zero_division();
        return a / b;
    } else {
        // The one overflowing quotient, the minimum over -1, wraps like the other signed operators.
        if (b == T(-1)) return natpy_native_wrap_neg(a);
        return static_cast<T>(natpy_ifloordiv(a, b));
    }
}

template <typename T>
    requires std::is_integral_v<T> && (!std::is_same_v<T, bool>)
T natpy_native_imod(T a, T b) {
    if constexpr (std::is_unsigned_v<T>) {
        if (b == 0) natpy_throw_zero_division();
        return a % b;
    } else {
        if (b == T(-1)) return T(0);
        return static_cast<T>(natpy_imod(a, b));
    }
}

// Exact by squaring, wrapping modulo 2**bits as C++ unsigned arithmetic does; a negative exponent
// goes through double.
template <typename T>
    requires std::is_integral_v<T> && (!std::is_same_v<T, bool>)
T natpy_native_ipow(T base, int64_t exp) {
    if (exp < 0) return static_cast<T>(std::llround(std::pow(static_cast<double>(base), static_cast<double>(exp))));
    uint64_t result = 1;
    uint64_t b = static_cast<uint64_t>(base);
    while (exp > 0) {
        if (exp & 1) result *= b;
        b *= b;
        exp >>= 1;
    }
    return static_cast<T>(result);
}

// `//`, `%` and `**` with the operand types deduced, as natpy_arith_add does.
template <typename A, typename B>
auto natpy_arith_floordiv(A a, B b) {
    using T = natpy_arith_t<A, B>;
    return natpy_native_ifloordiv<T>(static_cast<T>(a), static_cast<T>(b));
}

template <typename A, typename B>
auto natpy_arith_mod(A a, B b) {
    using T = natpy_arith_t<A, B>;
    return natpy_native_imod<T>(static_cast<T>(a), static_cast<T>(b));
}

template <typename A, typename N>
auto natpy_arith_pow(A a, N n) { return natpy_native_ipow<decltype(+a)>(a, static_cast<int64_t>(n)); }

// `//`, `%` and `**` of Python numbers whose C++ types only an instantiation tells: two ints as ints, else as floats.
template <typename A, typename B>
auto natpy_generic_floordiv(A a, B b) {
    if constexpr (std::is_integral_v<A> && std::is_integral_v<B>) return natpy_ifloordiv(a, b);
    else return natpy_ffloordiv(static_cast<double>(a), static_cast<double>(b));
}
template <typename A, typename B>
auto natpy_generic_mod(A a, B b) {
    if constexpr (std::is_integral_v<A> && std::is_integral_v<B>) return natpy_imod(a, b);
    else return natpy_fmod(static_cast<double>(a), static_cast<double>(b));
}
template <typename A, typename B>
auto natpy_generic_pow(A a, B b) {
    if constexpr (std::is_integral_v<A> && std::is_integral_v<B>) return natpy_int_pow(a, b);
    else return natpy_float_pow(static_cast<double>(a), static_cast<double>(b));
}
template <typename A, typename B>
double natpy_generic_truediv(A a, B b) {
    if constexpr (std::is_integral_v<A> && std::is_integral_v<B>) return natpy_truediv(static_cast<int64_t>(a), static_cast<int64_t>(b));
    else return natpy_truediv(static_cast<double>(a), static_cast<double>(b));
}
template <typename A, typename B>
auto natpy_generic_divmod(A a, B b) {
    return std::make_tuple(natpy_generic_floordiv(a, b), natpy_generic_mod(a, b));
}

// `/`, `//`, `%` and `**` on a type parameter whose Protocol declares the dunder: a number computes, a class has the member.
template <typename A, typename B>
decltype(auto) natpy_bound_truediv(const A& a, B&& b) {
    if constexpr (std::is_arithmetic_v<A>) return natpy_generic_truediv(a, b);
    else return natpy_member_access(a)->__truediv__(std::forward<B>(b));
}
template <typename A, typename B>
decltype(auto) natpy_bound_floordiv(const A& a, B&& b) {
    if constexpr (std::is_arithmetic_v<A>) return natpy_generic_floordiv(a, b);
    else return natpy_member_access(a)->__floordiv__(std::forward<B>(b));
}
template <typename A, typename B>
decltype(auto) natpy_bound_mod(const A& a, B&& b) {
    if constexpr (std::is_arithmetic_v<A>) return natpy_generic_mod(a, b);
    else return natpy_member_access(a)->__mod__(std::forward<B>(b));
}
template <typename A, typename B>
decltype(auto) natpy_bound_pow(const A& a, B&& b) {
    if constexpr (std::is_arithmetic_v<A>) return natpy_generic_pow(a, b);
    else return natpy_member_access(a)->__pow__(std::forward<B>(b));
}

// `divmod(a, b)` on two `int`s, on numbers of which one is a `float`, and on native ones.
inline std::tuple<int64_t, int64_t> natpy_idivmod(int64_t a, int64_t b) { return {natpy_ifloordiv(a, b), natpy_imod(a, b)}; }
inline std::tuple<double, double> natpy_fdivmod(double a, double b) { return {natpy_ffloordiv(a, b), natpy_fmod(a, b)}; }
template <typename T>
std::tuple<T, T> natpy_native_divmod(T a, T b) {
    return {natpy_native_ffloordiv<T>(a, b), natpy_native_fmod<T>(a, b)};
}
template <typename A, typename B>
auto natpy_arith_divmod(A a, B b) {
    return std::make_tuple(natpy_arith_floordiv(a, b), natpy_arith_mod(a, b));
}

// int(s)/float(s)/bool(s) (dunder-methods.md §3: "the language thinks of
// int/float/bool/str as types constructible from strings"). CPython's real
// `int(str)`/`float(str)` accept surrounding whitespace, an optional sign,
// and PEP 515 digit-group underscores (`"1_000"`); `bool(str)` is not a
// parse at all -- it's the same generic truthiness every other `bool(x)`
// uses (empty string false, any non-empty string true, even `"False"`), so
// it needs no helper here, only a real `str.__bool__` (builtins.py).
namespace detail {

inline std::string_view trim_ascii_ws(std::string_view s) {
    size_t b = 0, e = s.size();
    while (b < e && std::isspace(static_cast<unsigned char>(s[b]))) ++b;
    while (e > b && std::isspace(static_cast<unsigned char>(s[e - 1]))) --e;
    return s.substr(b, e - b);
}

// `s` as the ASCII parsers below read it; `held` keeps the text of one that is not ASCII.
inline std::string_view number_view(std::string_view s, std::string& held) {
    if (!unicode::detail::is_ascii(s)) s = held = unicode::number_text(s);
    return trim_ascii_ws(s);
}

// PEP 515 digit-group underscores: legal only directly between two ASCII
// digits (never leading/trailing/doubled/adjacent to a sign, `.`, or `e`).
// Returns nullopt on any misplaced underscore, else `digits` with every
// underscore removed.
inline std::optional<std::string> strip_valid_underscores(std::string_view digits) {
    std::string out;
    out.reserve(digits.size());
    for (size_t i = 0; i < digits.size(); ++i) {
        char c = digits[i];
        if (c != '_') {
            out.push_back(c);
            continue;
        }
        bool prev_digit = i > 0 && std::isdigit(static_cast<unsigned char>(digits[i - 1]));
        bool next_digit = i + 1 < digits.size() && std::isdigit(static_cast<unsigned char>(digits[i + 1]));
        if (!prev_digit || !next_digit) return std::nullopt;
    }
    return out;
}

} // namespace detail

inline std::string natpy_repr_escape_string(std::string_view s);  // repr.h

inline int64_t natpy_parse_int(std::string_view s) {
    std::string held;
    std::string_view trimmed = detail::number_view(s, held);
    std::optional<std::string> cleaned = detail::strip_valid_underscores(trimmed);
    std::string body = cleaned.value_or(std::string());
    // std::from_chars's integer overload -- unlike its floating-point one --
    // does not accept a leading '+' (only '-'); CPython's int("+5") is
    // valid, so strip an explicit '+' by hand before parsing.
    if (!body.empty() && body[0] == '+') body.erase(body.begin());
    bool ok = cleaned.has_value() && !body.empty();
    int64_t result = 0;
    if (ok) {
        auto [ptr, ec] = std::from_chars(body.data(), body.data() + body.size(), result, 10);
        ok = ec == std::errc() && ptr == body.data() + body.size();
        if (ec == std::errc::result_out_of_range && ptr == body.data() + body.size()) {
            natpy_throw_overflow_error("int() literal too large for a 64-bit int: " + natpy_repr_escape_string(s));
        }
    }
    if (!ok) {
        natpy_throw_value_error("invalid literal for int() with base 10: " + natpy_repr_escape_string(s));
    }
    return result;
}

// `int(s, base)` (CPython's PyLong_FromString): surrounding whitespace, an optional sign, a
// `0x`/`0o`/`0b` prefix matching `base` (or choosing it when `base` is 0, where a decimal literal
// may not start with `0` unless it is all zeros), and PEP 515 underscores between digits or after
// the prefix. A value past int64_t raises OverflowError (primitives.md §4.1).
inline int64_t natpy_parse_int_base(std::string_view s, int64_t base) {
    if (base != 0 && (base < 2 || base > 36)) natpy_throw_value_error("int() base must be >= 2 and <= 36, or 0");
    auto fail = [&]() {
        natpy_throw_value_error("invalid literal for int() with base " + std::to_string(base) + ": " +
                                natpy_repr_escape_string(s));
    };
    std::string held;
    std::string_view t = detail::number_view(s, held);
    bool negative = false;
    if (!t.empty() && (t[0] == '+' || t[0] == '-')) {
        negative = t[0] == '-';
        t.remove_prefix(1);
    }
    auto prefix_base = [&](std::string_view v) -> int64_t {
        if (v.size() < 2 || v[0] != '0') return 0;
        char c = static_cast<char>(std::tolower(static_cast<unsigned char>(v[1])));
        return c == 'x' ? 16 : c == 'o' ? 8 : c == 'b' ? 2 : 0;
    };
    int64_t effective = base;
    bool prefixed = false;
    if (int64_t pb = prefix_base(t); pb != 0 && (base == 0 || base == pb)) {
        effective = pb;
        prefixed = true;
        t.remove_prefix(2);
    } else if (base == 0) {
        effective = 10;
    }
    if (t.empty()) fail();
    // An underscore may follow the prefix, else it must sit between two digits.
    uint64_t magnitude = 0;
    const uint64_t limit = negative ? (static_cast<uint64_t>(INT64_MAX) + 1u) : static_cast<uint64_t>(INT64_MAX);
    bool overflow = false;
    bool prev_digit = prefixed;  // `0x_1f` is valid
    bool all_zero = true;
    for (size_t i = 0; i < t.size(); ++i) {
        const char c = t[i];
        if (c == '_') {
            if (!prev_digit || i + 1 == t.size()) fail();
            prev_digit = false;
            continue;
        }
        int d = -1;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (c >= 'a' && c <= 'z') d = c - 'a' + 10;
        else if (c >= 'A' && c <= 'Z') d = c - 'A' + 10;
        if (d < 0 || d >= effective) fail();
        prev_digit = true;
        if (d != 0) all_zero = false;
        if (!overflow) {
            if (magnitude > (limit - static_cast<uint64_t>(d)) / static_cast<uint64_t>(effective)) {
                overflow = true;
            } else {
                magnitude = magnitude * static_cast<uint64_t>(effective) + static_cast<uint64_t>(d);
            }
        }
    }
    // base 0 without a prefix: a decimal literal, where a leading zero is only valid for zero itself.
    if (base == 0 && !prefixed && t[0] == '0' && !all_zero) fail();
    if (overflow) natpy_throw_overflow_error("int() literal too large for a 64-bit int: " + natpy_repr_escape_string(s));
    if (negative) return static_cast<int64_t>(~magnitude + 1u);
    return static_cast<int64_t>(magnitude);
}

// `strtod` with a decimal point whatever `locale.setlocale` chose. std::from_chars would be the natural choice, but libc++
// has it for floats only from macOS 26 on.
inline double natpy_strtod(const char* text, char** end) {
#if defined(_WIN32)
    static const _locale_t plain = ::_create_locale(LC_ALL, "C");  // natpy-state: the same locale in every image
    return ::_strtod_l(text, end, plain);
#elif defined(__APPLE__)
    return ::strtod_l(text, end, LC_C_LOCALE);
#else
    static const locale_t plain = ::newlocale(LC_ALL_MASK, "C", locale_t{});  // natpy-state: the same locale in every image
    return ::strtod_l(text, end, plain);
#endif
}

inline double natpy_parse_float(std::string_view s) {
    std::string held;
    std::string_view trimmed = detail::number_view(s, held);
    std::optional<std::string> cleaned = detail::strip_valid_underscores(trimmed);
    std::string body = cleaned.value_or(std::string());
    // strtod also takes hexadecimal floats, `nan(...)` and leading white space.
    bool ok = !body.empty() && body.find_first_of("xX( \t\n\v\f\r") == std::string::npos;
    double result = 0.0;
    if (ok) {
        // Its grammar is float()'s: an optional sign, digits, "inf"/"infinity"/"nan" in any case; a literal too large
        // is an infinity in CPython too.
        const char* begin = body.c_str();
        char* end = nullptr;
        result = natpy_strtod(begin, &end);
        ok = end == begin + body.size();
    }
    if (!ok) {
        natpy_throw_value_error("could not convert string to float: " + natpy_repr_escape_string(s));
    }
    return result;
}

} // namespace rt
} // namespace NatPy

