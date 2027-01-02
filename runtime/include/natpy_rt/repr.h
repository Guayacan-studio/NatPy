#pragma once

// Stringification for `print()`/`str()`/`repr()` (05-stdlib/builtins.md
// §4: a small, bounded set of compiler-recognized intrinsics -- the
// checker/codegen side lives in sema/checker.cpp and codegen/emit_source.cpp,
// literal-name-recognized the same way `len`/`isinstance` are; this header
// is the one piece of genuinely necessary C++ (formatting an arbitrary,
// statically-typed value has no reasonable NatPy-Python expression).
//
// `natpy_repr(x)` mirrors Python's `repr()`; `natpy_str(x)` mirrors `str()`.
// Both return `Ref<builtins::str>` (never a bare C++ string): every
// intermediate step works over `std::string` (the same UTF-8 representation
// `StringStorage`/`builtins::str` store internally, see string.h), so no
// re-encoding happens anywhere in this file -- `natpy_print` hands the
// bytes straight to `stdout`. The `_utf8` helpers below
// (`natpy_repr_utf8`/`natpy_str_utf8`) do the string-level work and never
// touch `str` itself, so they stay usable even at points in a generated
// translation unit where `builtins::str` is only forward-declared; the
// public `natpy_repr`/`natpy_str` wrappers are generic templates that defer
// the `natpy_make_ref<str>(...)` call (and hence `str`'s completeness requirement)
// to their instantiation point, which is always a real call site where
// `str`'s full definition is already visible.
//
// For every type except `str` itself and a user class defining `__str__`,
// the two agree (matching CPython: `list`/`dict`/`set`/`tuple` have no
// separate `__str__`, and `str(x)` on those two falls back to `repr(x)`
// the same way CPython's `object.__str__` does).
//
// KNOWN GAPS (approximations, not exhaustive CPython fidelity):
//   - string repr escaping handles quote choice, backslash, \n/\r/\t, and
//     every other C0 control byte plus DEL (`\xNN`, matching CPython exactly
//     for the ASCII range) but not full non-ASCII/unicode escape fidelity:
//     CPython additionally escapes non-printable *non-ASCII* codepoints
//     (categories Cc/Cf/Cs/Co/Cn, plus separators other than plain space) as
//     `\xNN`/`\uNNNN`/`\UNNNNNNNN`, which requires Unicode category tables
//     this runtime does not carry. A printable non-ASCII string (the
//     overwhelming common case: accented letters, CJK, emoji) reprs
//     correctly; a string containing an exotic non-printable codepoint does
//     not.
//   - a user reference-type class with neither __str__ nor __repr__ gets
//     CPython's "<module.Class object at 0x...>" shape (object.h's
//     object::natpy_dynamic_repr_utf8), but the address it embeds is this
//     process's, so the string can never match a differential CPython run
//     verbatim -- only modulo the address.
//   - a @value_type dataclass (including a compiled enum value with no
//     __repr__/__str__ of its own) with no __repr__ gets a
//     "<module.Class object>" fallback rather than CPython's field-by-field
//     dataclass repr, because the compiler does not synthesize a dataclass
//     __repr__ at all yet.

#include <charconv>
#include <cmath>
#include <cstdio>
#include <concepts>
#include <optional>
#include <string>
#include <string_view>
#include <tuple>
#include <type_traits>
#include <utility>
#include <vector>

#include "collections.h"
#include "dunder_concepts.h"
#include "object.h"
#include "string.h"
#include "unicode.h"

namespace NatPy {
namespace builtins {
class str;
}
namespace rt {

// ---- UTF-8-backed reference-type detection -----------------------------
//
// Matches `StringStorage` and `builtins::str` (both expose a `bytes()`
// returning their UTF-8 buffer as a `std::string_view`) without naming
// either type directly -- keeps this header decoupled from `str`'s full
// definition (see the file header comment).
template <typename T>
concept NatpyHasBytes = requires(T& t) {
    { t.bytes() } -> std::convertible_to<std::string_view>;
};

// ---- dunder detection ---------------------------------------------------
//
// `T&`, not `const T&`: compiler-emitted methods (emit_header.cpp) are
// never const-qualified (Python has no const-method concept), so a
// const-qualified requires-expression would SFINAE these away even when
// the method is genuinely present -- calling a non-const member through
// `v->...()` on a `const Ref<T>&` is still fine, since Ref<T>'s constness
// only protects the handle, not the pointee (ordinary smart-pointer const
// semantics).
//
// Declared up here, above the forward declarations, because the value-type
// `natpy_repr_utf8`/`natpy_str_utf8` overloads below are constrained on them
// and every one of this file's mutually recursive templates must see those
// declarations at its own definition point: a value type lives in the
// generated module's namespace, so ADL at the instantiation point never
// reaches `NatPy::rt`.
template <typename T>
concept NatpyHasDunderRepr = requires(T& t) {
    { t.__repr__() } -> std::convertible_to<Ref<NatPy::builtins::str>>;
};
template <typename T>
concept NatpyHasDunderStr = requires(T& t) {
    { t.__str__() } -> std::convertible_to<Ref<NatPy::builtins::str>>;
};

// ---- compiled-value-type detection -------------------------------------
//
// A `@value_type` dataclass -- or a compiled `enum.Enum`/`IntEnum`/`StrEnum`
// value (value-vs-reference.md §7) -- lowers to a flat struct that does NOT
// inherit `object` (value-vs-reference.md §2), so neither the `Ref<T>`
// overloads nor the primitive ones below apply to it. It is recognized
// structurally by the per-class `type` descriptor codegen emits into every
// compiled class body, value types included (emit_header.cpp's
// emit_type_descriptor): matching on `s__class__()` keeps this overload set
// from swallowing unrelated non-NatPy class types -- `std::optional`/
// `std::tuple` (which have their own overloads below) and any raw C++ type
// reached through cpp-glue.md's primitives.
template <typename T>
concept NatpyCompiledValueType =
    std::is_class_v<T> && (!std::is_base_of_v<object, T>) && (!is_ref<T>::value) &&
    (!is_nullable_ref<T>::value) && requires { T::s__class__(); };

// ---- forward declarations (mutually recursive) -------------------------

inline std::string natpy_repr_utf8(int64_t v);
inline std::string natpy_repr_utf8(double v);
inline std::string natpy_repr_utf8(float v);
inline std::string natpy_repr_utf8(bool v);
// A native integer other than `int64_t` (`cython.size_t`, `cython.libc.stdint.*`): an exact match,
// where the overloads above would each need an ambiguous conversion.
template <typename T>
    requires std::is_integral_v<T> && (!std::is_same_v<T, bool>) && (!std::is_same_v<T, int64_t>)
std::string natpy_repr_utf8(T v) {
    return std::to_string(v);
}
// A bare `None` literal (emitted as `nullptr`).
inline std::string natpy_repr_utf8(std::nullptr_t) { return "None"; }

template <typename... Ts>
std::string natpy_repr_utf8(const std::tuple<Ts...>& v);
template <typename T>
std::string natpy_repr_utf8(const std::optional<T>& v);
template <typename T>
std::string natpy_repr_utf8(const NullableRef<T>& v);
template <typename T>
    requires NatpyHasBytes<T>
std::string natpy_repr_utf8(const Ref<T>& v);
// A class/type descriptor itself (`self.__class__`, a bare class name used
// as a value, classes-inheritance.md's `type(x)`/`x.__class__` row -- always
// a `Ref<T::type_npy7>`, itself `NatPy::rt::type`-derived) gets its own
// overload, excluded from the ordinary object-instance one just below (its
// constraint explicitly excludes `NatPy::rt::type`-derived `T`, so the two
// never both become viable for the same `T` -- these are plain `requires`
// boolean expressions, not concepts, so C++20 constraint subsumption cannot
// order them the way it would two concepts): reporting `<module.Class
// object at 0x...>` off the descriptor's *own* `__class__()` would just say
// "<type object at 0x...>" for every class alike (a type descriptor's
// `__class__()` is always the builtin `type` singleton, object.h), losing
// the one piece of information -- the class's name -- worth reporting at
// all. `__name__`/`__module__` are read directly off the descriptor
// instead, CPython-`repr(SomeClass)`-shaped (`<class 'module.Name'>`).
template <typename T>
    requires std::is_base_of_v<NatPy::rt::type, T>
std::string natpy_repr_utf8(const Ref<T>& v);
template <typename T>
    requires std::is_base_of_v<NatPy::rt::type, T>
std::string natpy_repr_utf8(T* v);
template <typename T>
    requires std::is_base_of_v<object, T> && (!std::is_base_of_v<NatPy::rt::type, T>) && (!NatpyHasBytes<T>)
std::string natpy_repr_utf8(const Ref<T>& v);
// A raw `T*` (not `Ref<T>`): the shape a borrowed/refcount-elided handle has
// (analysis/refcount_elision.cpp's non-owning `T&`/`T*` parameters --
// `self` inside a method is the most common case, since it is always a bare
// `this`, never a `Ref<T>`). Without this overload, `T*` falls through to
// the fixed `natpy_repr_utf8(bool)` overload via an implicit pointer-to-bool
// conversion, silently printing "True"/"False" instead of the object's
// repr -- worse than a compile error, since it looks like a working program.
template <typename T>
    requires std::is_base_of_v<object, T> && (!std::is_base_of_v<NatPy::rt::type, T>) && (!NatpyHasBytes<T>)
std::string natpy_repr_utf8(T* v);
template <typename T>
    requires NatpyCompiledValueType<T>
std::string natpy_repr_utf8(const T& v);
// A non-NatPy-compiled value struct: `NatpyValueStruct<T>` (dunder_concepts.h)
// is broader than `NatpyCompiledValueType` above -- it accepts any non-
// `object`-derived class type that isn't a known RT wrapper shape (Ref/
// NullableRef/optional/tuple/basic_string), including a raw C++ type reached
// through cpp-glue.md's primitives, which has no synthesized `s__class__()`
// to report a class name through. Explicitly excludes
// `NatpyCompiledValueType<T>` so the two overloads never both become viable
// for the same `T` (a genuine NatPy value type/enum always prefers the richer
// overload above, with its `<module.Class object>` fallback).
template <typename T>
    requires NatpyValueStruct<T> && (!NatpyCompiledValueType<T>) && (!natpy_is_function_v<T>)
std::string natpy_repr_utf8(const T& v);
template <typename R, typename... A>
std::string natpy_repr_utf8(const Function<R(A...)>& f);
template <typename R, typename... A>
std::string natpy_repr_utf8(R (*f)(A...));
template <typename R, typename... A>
std::string natpy_repr_utf8(R (*f)(A...) noexcept);

template <typename T>
std::string natpy_str_utf8(const T& v);
template <typename T>
    requires NatpyCompiledValueType<T>
std::string natpy_str_utf8(const T& v);
// str() of `T | None` is str() of the value (repr only for the containers that nest it).
template <typename T>
std::string natpy_str_utf8(const std::optional<T>& v);
template <typename T>
std::string natpy_str_utf8(const NullableRef<T>& v);
template <typename T>
    requires NatpyHasBytes<T>
std::string natpy_str_utf8(const Ref<T>& v);
// `str()` of a class/type descriptor is CPython's own `str(x) == repr(x)`
// default for `type` -- see the matching `natpy_repr_utf8` overloads above.
template <typename T>
    requires std::is_base_of_v<NatPy::rt::type, T>
std::string natpy_str_utf8(const Ref<T>& v);
template <typename T>
    requires std::is_base_of_v<NatPy::rt::type, T>
std::string natpy_str_utf8(T* v);
template <typename T>
    requires std::is_base_of_v<object, T> && (!std::is_base_of_v<NatPy::rt::type, T>) && (!NatpyHasBytes<T>)
std::string natpy_str_utf8(const Ref<T>& v);
// Raw-pointer counterpart of the `Ref<T>` overload just above -- see the
// matching `natpy_repr_utf8(T*)` forward declaration's comment.
template <typename T>
    requires std::is_base_of_v<object, T> && (!std::is_base_of_v<NatPy::rt::type, T>) && (!NatpyHasBytes<T>)
std::string natpy_str_utf8(T* v);

// A caught exception (`except E as e` binds `const E&`) or any other object
// reached by reference rather than through a handle.
template <typename T>
    requires std::is_base_of_v<object, T> && (!std::is_base_of_v<NatPy::rt::type, T>) && (!NatpyHasBytes<T>)
std::string natpy_repr_utf8(const T& v);
template <typename T>
    requires std::is_base_of_v<object, T> && (!std::is_base_of_v<NatPy::rt::type, T>) && (!NatpyHasBytes<T>)
std::string natpy_str_utf8(const T& v);

template <typename T>
Ref<NatPy::builtins::str> natpy_repr(const T& v);
template <typename T>
Ref<NatPy::builtins::str> natpy_str(const T& v);

// ---- string escaping / quoting (repr(str) only) -----------------------

inline std::string natpy_repr_escape_string(std::string_view s) {
    // Python prefers single quotes, switching to double quotes only when
    // the content has a `'` but no `"` (so the common "it's" case doesn't
    // need backslash-escaping).
    bool has_single = s.find('\'') != std::string_view::npos;
    bool has_double = s.find('"') != std::string_view::npos;
    char quote = (has_single && !has_double) ? '"' : '\'';

    std::string out;
    out.reserve(s.size() + 2);
    out += quote;
    for (size_t i = 0; i < s.size();) {
        const unsigned char c = static_cast<unsigned char>(s[i]);
        if (c >= 0x80) {
            // A non-ASCII character str.isprintable() rejects (U+00A0, U+00AD, U+2028, C1 controls, unassigned...)
            // is escaped in the shortest of CPython's \xNN / \uNNNN / \UNNNNNNNN forms; the rest stay as written.
            const size_t start = i;
            const uint32_t cp = unicode::decode(s, i);
            if (unicode::is_printable(cp)) {
                out.append(s.substr(start, i - start));
            } else {
                char buf[11];
                if (cp <= 0xFF) {
                    std::snprintf(buf, sizeof(buf), "\\x%02x", static_cast<unsigned>(cp));
                } else if (cp <= 0xFFFF) {
                    std::snprintf(buf, sizeof(buf), "\\u%04x", static_cast<unsigned>(cp));
                } else {
                    std::snprintf(buf, sizeof(buf), "\\U%08x", static_cast<unsigned>(cp));
                }
                out += buf;
            }
            continue;
        }
        ++i;
        if (c == static_cast<unsigned char>(quote) || c == '\\') {
            out += '\\';
            out += static_cast<char>(c);
        } else if (c == '\n') {
            out += "\\n";
        } else if (c == '\r') {
            out += "\\r";
        } else if (c == '\t') {
            out += "\\t";
        } else if (c < 0x20 || c == 0x7f) {
            // Every other C0 control and DEL: `\xNN`, lowercase hex, always
            // 2 digits (matches CPython's repr() exactly for these bytes).
            char buf[5];
            std::snprintf(buf, sizeof(buf), "\\x%02x", c);
            out += buf;
        } else {
            out += static_cast<char>(c);
        }
    }
    out += quote;
    return out;
}

// ---- primitives ---------------------------------------------------------

inline std::string natpy_repr_utf8(int64_t v) { return std::to_string(v); }

inline std::string natpy_repr_utf8(bool v) { return v ? "True" : "False"; }

// Shortest round-trip digits of a finite positive `v` == 0.d1d2... * 10^decpt, in v's own
// precision: a `float` (`cython.float`) round-trips as a float, so 0.1f prints as 0.1.
template <typename F>
    requires std::is_floating_point_v<F>
void natpy_float_shortest_digits(F v, std::string& digits, int& decpt) {
    char buf[64];
    auto res = std::to_chars(buf, buf + sizeof(buf), v, std::chars_format::scientific);
    std::string_view s(buf, static_cast<size_t>(res.ptr - buf));
    size_t e = s.find('e');
    digits.clear();
    for (size_t i = 0; i < e; ++i) {
        if (s[i] != '.') digits += s[i];
    }
    int exp10 = 0;
    std::from_chars(s.data() + e + 1 + (s[e + 1] == '+' ? 1 : 0), s.data() + s.size(), exp10);
    decpt = exp10 + 1;
}

// Python's `e+NN` exponent suffix: explicit sign, at least two digits.
inline std::string natpy_float_exponent_text(int exp10, bool upper) {
    std::string out(1, upper ? 'E' : 'e');
    out += exp10 < 0 ? '-' : '+';
    int a = exp10 < 0 ? -exp10 : exp10;
    if (a < 10) out += '0';
    out += std::to_string(a);
    return out;
}

// CPython's repr() of a finite non-negative float: scientific iff exponent < -4 or >= 16.
template <typename F>
    requires std::is_floating_point_v<F>
std::string natpy_float_repr_abs(F v) {
    if (v == F(0)) return "0.0";
    std::string digits;
    int decpt = 0;
    natpy_float_shortest_digits(v, digits, decpt);
    if (decpt > -4 && decpt <= 16) {
        if (decpt <= 0) return "0." + std::string(static_cast<size_t>(-decpt), '0') + digits;
        if (static_cast<size_t>(decpt) >= digits.size())
            return digits + std::string(static_cast<size_t>(decpt) - digits.size(), '0') + ".0";
        return digits.substr(0, static_cast<size_t>(decpt)) + "." + digits.substr(static_cast<size_t>(decpt));
    }
    std::string out = digits.substr(0, 1);
    if (digits.size() > 1) out += "." + digits.substr(1);
    return out + natpy_float_exponent_text(decpt - 1, false);
}

inline std::string natpy_repr_utf8(double v) {
    if (std::isnan(v)) return "nan";
    if (std::isinf(v)) return v < 0 ? "-inf" : "inf";
    std::string body = natpy_float_repr_abs(std::fabs(v));
    return std::signbit(v) ? "-" + body : body;
}

inline std::string natpy_repr_utf8(float v) {
    if (std::isnan(v)) return "nan";
    if (std::isinf(v)) return v < 0 ? "-inf" : "inf";
    std::string body = natpy_float_repr_abs(std::fabs(v));
    return std::signbit(v) ? "-" + body : body;
}

template <typename T>
    requires NatpyHasBytes<T>
std::string natpy_repr_utf8(const Ref<T>& v) {
    if (!v) return "None";
    return natpy_repr_escape_string(v->bytes());
}

template <typename T>
    requires NatpyHasBytes<T>
std::string natpy_str_utf8(const Ref<T>& v) {
    if (!v) return "None";
    return std::string(v->bytes());
}

// ---- containers ---------------------------------------------------------
//
// `list[T]`/`dict[K, V]`/`set[T]`/`frozenset[T]`/`bytearray`/`bytes` are
// all real stdlib classes now (natpy_stdlib/builtins.py), each declaring
// its own ordinary Python `__repr__` -- the generic `Ref<T>` fallback below
// (dispatching on `NatpyHasDunderRepr`) picks it up automatically, no
// overload needed here for any of them anymore.

// ---- tuple (value type, no Ref<T> wrapper) -------------------------------

template <typename Tuple, size_t... Is>
std::string natpy_repr_utf8_tuple_impl(const Tuple& t, std::index_sequence<Is...>) {
    std::vector<std::string> parts = {natpy_repr_utf8(std::get<Is>(t))...};
    std::string out = "(";
    for (size_t i = 0; i < parts.size(); ++i) {
        if (i != 0) out += ", ";
        out += parts[i];
    }
    if (parts.size() == 1) out += ",";
    out += ")";
    return out;
}

template <typename... Ts>
std::string natpy_repr_utf8(const std::tuple<Ts...>& v) {
    return natpy_repr_utf8_tuple_impl(v, std::index_sequence_for<Ts...>{});
}

// ---- nullable value/reference wrappers -----------------------------------

template <typename T>
std::string natpy_repr_utf8(const std::optional<T>& v) {
    if (!v.has_value()) return "None";
    return natpy_repr_utf8(*v);
}

template <typename T>
std::string natpy_repr_utf8(const NullableRef<T>& v) {
    if (v.is_none()) return "None";
    return natpy_repr_utf8(v.unwrap());
}

template <typename T>
std::string natpy_str_utf8(const std::optional<T>& v) {
    if (!v.has_value()) return "None";
    return natpy_str_utf8(*v);
}

template <typename T>
std::string natpy_str_utf8(const NullableRef<T>& v) {
    if (v.is_none()) return "None";
    return natpy_str_utf8(v.unwrap());
}

// ---- user-defined reference-type classes ---------------------------------
//
// When `T` declares the dunder, the call is resolved statically here -- the
// fast, common path. Otherwise the value is *only* known dynamically: `T` may
// be `object` itself (a boxed primitive/value type, or a reference instance
// upcast into an `object`-typed slot -- value-vs-reference.md §6), or an
// ancestor of a subclass that does declare the dunder. Both cases route
// through `object`'s virtual dispatch point (detail/object_gc.h,
// detail/object_refcount.h), whose overriders are `Boxed<T>` and every
// compiled reference class -- never a hardcoded placeholder string, which is
// what made `print(o)` on an `object`-typed slot lose the value entirely.

template <typename T>
    requires std::is_base_of_v<object, T> && (!std::is_base_of_v<NatPy::rt::type, T>) && (!NatpyHasBytes<T>)
std::string natpy_repr_utf8(const Ref<T>& v) {
    if (!v) return "None";
    if constexpr (NatpyHasDunderRepr<T>) {
        return natpy_str_utf8(v->__repr__());
    } else {
        return v->natpy_dynamic_repr_utf8();
    }
}

template <typename T>
    requires std::is_base_of_v<object, T> && (!std::is_base_of_v<NatPy::rt::type, T>) && (!NatpyHasBytes<T>)
std::string natpy_str_utf8(const Ref<T>& v) {
    if (!v) return "None";
    if constexpr (NatpyHasDunderStr<T>) {
        return natpy_str_utf8(v->__str__());
    } else {
        return v->natpy_dynamic_str_utf8();  // a subclass may define `__str__`
    }
}

// ---- borrowed/refcount-elided handles (raw `T*`, e.g. `self`) -------------
//
// Mirrors the two `Ref<T>` overloads directly above, body-for-body: a
// borrowed reference (refcount-elision.md's non-owning `T&`/`T*` params,
// most commonly a method's own `self`, which always lowers to a bare
// `this`) is never wrapped in `Ref<T>`, so without these overloads it would
// otherwise only match `natpy_repr_utf8(bool)` through an implicit
// pointer-to-bool conversion.

template <typename T>
    requires std::is_base_of_v<object, T> && (!std::is_base_of_v<NatPy::rt::type, T>) && (!NatpyHasBytes<T>)
std::string natpy_repr_utf8(T* v) {
    if (v == nullptr) return "None";
    if constexpr (NatpyHasDunderRepr<T>) {
        return natpy_str_utf8(v->__repr__());
    } else {
        return v->natpy_dynamic_repr_utf8();
    }
}

template <typename T>
    requires std::is_base_of_v<object, T> && (!std::is_base_of_v<NatPy::rt::type, T>) && (!NatpyHasBytes<T>)
std::string natpy_str_utf8(T* v) {
    if (v == nullptr) return "None";
    if constexpr (NatpyHasDunderStr<T>) {
        return natpy_str_utf8(v->__str__());
    } else {
        return v->natpy_dynamic_str_utf8();  // a subclass may define `__str__`
    }
}

template <typename T>
    requires std::is_base_of_v<object, T> && (!std::is_base_of_v<NatPy::rt::type, T>) && (!NatpyHasBytes<T>)
std::string natpy_repr_utf8(const T& v) {
    return natpy_repr_utf8(const_cast<T*>(&v));
}

template <typename T>
    requires std::is_base_of_v<object, T> && (!std::is_base_of_v<NatPy::rt::type, T>) && (!NatpyHasBytes<T>)
std::string natpy_str_utf8(const T& v) {
    return natpy_str_utf8(const_cast<T*>(&v));
}

// ---- exceptions: CPython's single-argument str()/repr() ---------------------

// Any value as an `object | None` slot: references upcast, values box, None stays None.
inline NullableRef<object> natpy_to_nullable_object(std::nullptr_t) { return NullableRef<object>(); }
template <typename T>
NullableRef<object> natpy_to_nullable_object(const T& v) {
    if constexpr (natpy_is_none_value_v<T>) {
        return NullableRef<object>();  // `builtins._NoneType`
    } else if constexpr (is_nullable_ref<T>::value) {
        return v.is_none() ? NullableRef<object>() : natpy_to_nullable_object(v.unwrap());
    } else if constexpr (is_ref<T>::value) {
        return NullableRef<object>(Ref<object>(v));
    } else if constexpr (is_std_optional<T>::value) {
        return v.has_value() ? natpy_to_nullable_object(*v) : NullableRef<object>();
    } else {
        return NullableRef<object>(natpy_box(v));
    }
}

// Collects an exception constructor's arguments, a `*seq` spread included, into
// CPython's BaseException str()/repr() form for 0, 1 or N arguments.
struct NatpyExceptionArgsBuilder {
    NatpyExceptionArgs out;
    std::string single_str;

    template <typename T>
    NatpyExceptionArgsBuilder& add(const T& v) {
        if (out.count != 0) out.repr_args += ", ";
        out.repr_args += natpy_repr_utf8(v);
        if (out.count == 0) single_str = natpy_str_utf8(v);
        out.values.push_back(natpy_to_nullable_object(v));
        ++out.count;
        return *this;
    }
    template <typename Seq>
    NatpyExceptionArgsBuilder& add_all(const Seq& seq) {
        for (const auto& e : *seq) add(e);
        return *this;
    }
    NatpyExceptionArgs finish() {
        out.str_text = out.count == 0 ? std::string() : out.count == 1 ? single_str : "(" + out.repr_args + ")";
        return std::move(out);
    }
};

template <typename... Args>
NatpyExceptionArgs natpy_exception_args(const Args&... args) {
    NatpyExceptionArgsBuilder b;
    (b.add(args), ...);
    return b.finish();
}

// Construction of an exception class with an `__init__` of its own: natpy_make_init, except that the first `N`
// arguments (the positional ones; the last a `*args` pack when `Pack`) are `e.args` when no `__init__` that ran
// reached the builtin one -- what BaseException.__new__ stores in CPython (exceptions.md §5).
template <typename T, size_t N, bool Pack = false, typename... A>
Ref<T> natpy_make_exception(const A&... a) {
    Ref<T> r = natpy_make_ref<T>();
    r->__init__(a...);
    Exception& base = *r;  // whose members a field of the class may hide
    if (base.natpy_args().has_value() || !base.message().empty()) return r;
    NatpyExceptionArgsBuilder b;
    auto add = [&]<size_t I>(const auto& v) {
        if constexpr (Pack && I + 1 == N) {
            b.add_all(v);
        } else if constexpr (I < N && std::is_same_v<std::remove_cvref_t<decltype(v)>, std::nullopt_t>) {
            b.add(nullptr);
        } else if constexpr (I < N) {
            b.add(v);
        }
    };
    [&]<size_t... I>(std::index_sequence<I...>) {
        (add.template operator()<I>(a), ...);
    }(std::index_sequence_for<A...>{});
    base.__init__(b.finish());
    return r;
}

// `raise E(a, b, ...)` of a builtin exception, out of line: one call at the raise site instead of the inlined
// natpy_make_ref + argument-record construction. The arguments are evaluated by the caller, left to right, as before.
template <typename E, typename... A>
[[noreturn]] NATPY_RT_COLD_NOINLINE void natpy_raise_new(const A&... a) {
    natpy_raise(natpy_make_ref<E>(natpy_exception_args(a...)));
}

// `except E as e:`: the handled exception, which the clause's test found to be an `E`.
template <typename E>
Ref<E> natpy_caught(const NullableRef<Exception>& handled) {
    return natpy_self_ref(natpy_unchecked_cast<E>(handled.get()));
}

// `assert test` with no message.
[[noreturn]] NATPY_RT_COLD_NOINLINE inline void natpy_assertion_failed() { natpy_raise_new<AssertionError>(); }
template <typename Test>
NATPY_RT_FORCE_INLINE inline void natpy_assert(const Test& test) {
    if (!test) [[unlikely]] natpy_assertion_failed();
}

// `raise E("literal")`: the same for one string-literal argument. `S` is `builtins::str` (the caller names it, so
// the runtime never spells the stdlib type).
template <typename E, typename S>
[[noreturn]] NATPY_RT_COLD_NOINLINE void natpy_raise_lit(StaticStr text) {
    natpy_raise(natpy_make_ref<E>(natpy_exception_args(natpy_make_ref<S>(text))));
}

// `raise E(<non-trivial args>)`: `make_args` is a lambda returning the `NatpyExceptionArgs` record, so the argument
// expressions (concatenation, formatting, calls) are evaluated inside this out-of-line instantiation, left to right,
// exactly as at the old inline site. An exception thrown while building them propagates from here unchanged.
template <typename E, typename F>
[[noreturn]] NATPY_RT_COLD_NOINLINE void natpy_raise_built(F&& make_args) {
    natpy_raise(natpy_make_ref<E>(make_args()));
}

// `raise E(...) from cause`: the exception is built first, then `cause()` is evaluated and stored as `__cause__`
// (setting `__suppress_context__`, `from None` included), then raised -- the order of the former inline form.
template <typename E, typename F, typename C>
[[noreturn]] NATPY_RT_COLD_NOINLINE void natpy_raise_from(F&& make_args, C&& cause) {
    auto exc = natpy_make_ref<E>(make_args());
    Exception& base = *exc;  // whose members a field of the class may hide
    base.cause = cause();
    base.suppress_context = true;
    natpy_raise(std::move(exc));
}

// A runtime-raised exception (std::string constructor) has one str argument, `message()`.
template <typename E>
std::string natpy_exception_str_utf8(E* e) {
    const std::optional<NatpyExceptionArgs>& a = e->natpy_args();
    bool key_error = !e->natpy_message_is_str();
    if (a.has_value()) return key_error && a->count == 1 ? a->repr_args : a->str_text;
    return key_error ? natpy_repr_escape_string(e->message()) : e->message();
}

template <typename E>
std::string natpy_exception_repr_utf8(E* e) {
    const std::optional<NatpyExceptionArgs>& a = e->natpy_args();
    std::string arg = a.has_value() ? a->repr_args : natpy_repr_escape_string(e->message());
    return std::string(e->__class__()->__name__) + "(" + arg + ")";
}

// `e.args`'s values (exceptions.md §5); `S` is `builtins::str`, deferred to instantiation.
template <typename S>
std::vector<NullableRef<object>> natpy_exception_arg_values(const Exception& e) {
    if (e.natpy_args().has_value()) return e.natpy_args()->values;
    return {NullableRef<object>(Ref<object>(natpy_make_ref<S>(e.message())))};
}
template <typename S, typename E>
std::vector<NullableRef<object>> natpy_exception_arg_values(const Ref<E>& e) {
    return natpy_exception_arg_values<S>(static_cast<const Exception&>(*e));
}
template <typename S, typename E>
std::vector<NullableRef<object>> natpy_exception_arg_values(E* e) {
    return natpy_exception_arg_values<S>(static_cast<const Exception&>(*e));
}

// A container lookup miss: `KeyError(key)`.
template <typename K>
[[noreturn]] void natpy_throw_key_error(const K& key) {
    natpy_raise(natpy_make_ref<KeyError>(natpy_exception_args(key)));
}

// ---- class/type descriptors (`self.__class__`, a bare class name, `type(x)`) ----
//
// `T` here is itself `NatPy::rt::type`-derived (a `<Class>::type_npy7`, or
// `NatPy::rt::type` itself for `type(type_instance)`/nested metaclass-ish
// cases) -- i.e. `v`/`*v` names a *class*, not an instance of one. Reporting
// it through the ordinary object-instance overloads above would call
// `v->natpy_dynamic_repr_utf8()`, which reads `v`'s own `__class__()` --
// always the builtin `type` singleton (object.h), since a type descriptor's
// class never overrides `__class__()` (emit_type_descriptor only emits that
// override on the *outer* class, not on its nested `type_npy7`) -- so every
// class would repr identically as "<type object at 0x...>", the one piece of
// information actually worth reporting (which class) lost. `__name__`/
// `__module__` live directly on `v`/`*v` (`NatPy::rt::type`'s own fields),
// so this reads them straight off instead, CPython-`repr(SomeClass)`-shaped.
// No address: unlike an arbitrary instance, a class descriptor is a
// process-wide singleton (`s__class__()`'s function-local static), so
// there's no "which instance" ambiguity an address would disambiguate.

template <typename T>
    requires std::is_base_of_v<NatPy::rt::type, T>
std::string natpy_repr_utf8(const Ref<T>& v) {
    if (!v) return "None";
    return "<class '" + natpy_qualified_type_name(v) + "'>";
}

template <typename T>
    requires std::is_base_of_v<NatPy::rt::type, T>
std::string natpy_str_utf8(const Ref<T>& v) {
    return natpy_repr_utf8(v);
}

template <typename T>
    requires std::is_base_of_v<NatPy::rt::type, T>
std::string natpy_repr_utf8(T* v) {
    // Deliberately not `natpy_qualified_type_name(Ref<type>(v))`: `Ref<T>`'s
    // raw-pointer constructor assumes it is adopting ownership of a
    // brand-new object (it does not retain) -- wrapping a borrowed `v` in
    // one and letting it go out of scope at the end of this expression
    // would release a reference this function never owned. `__name__`/
    // `__module__` are read directly off `v` instead, matching
    // `natpy_qualified_type_name`'s own logic without the ownership risk.
    if (v == nullptr) return "None";
    std::string out;
    if (v->__module__ != "builtins") {
        out += std::string(v->__module__);
        out += '.';
    }
    out += std::string(v->__name__);
    return "<class '" + out + "'>";
}

template <typename T>
    requires std::is_base_of_v<NatPy::rt::type, T>
std::string natpy_str_utf8(T* v) {
    return natpy_repr_utf8(v);
}

// ---- a class's dynamic repr/str ------------------------------------------
//
// A class's NatpyDynOps `repr`/`str` entries (type_info.h) call one of these
// with the complete object. A template taking `T*`: `T` is dependent, so
// `builtins::str`'s completeness (needed by `NatpyHasDunderRepr`'s
// `Ref<str>` conversion check) is only required at the point of
// instantiation -- end of the generated translation unit -- not at the end of
// the class body being emitted, which for `str` itself would be inside its
// own definition.
//
// The `else` branches serve a class that declares neither dunder: `object`'s
// default, called statically (the dispatcher would come back here).
template <typename T>
std::string natpy_dynamic_repr_utf8_of(T* self) {
    if constexpr (NatpyHasDunderRepr<T>) {
        return natpy_str_utf8(self->__repr__());
    } else if constexpr (std::is_base_of_v<Exception, T>) {
        return natpy_exception_repr_utf8(static_cast<Exception*>(self));
    } else {
        return self->NatPy::rt::object::natpy_default_repr_utf8();
    }
}

template <typename T>
std::string natpy_dynamic_str_utf8_of(T* self) {
    if constexpr (NatpyHasDunderStr<T>) {
        return natpy_str_utf8(self->__str__());
    } else if constexpr (std::is_base_of_v<Exception, T>) {
        // BaseException has a `__str__` of its own, which a class's `__repr__` does not replace.
        return natpy_exception_str_utf8(static_cast<Exception*>(self));
    } else if constexpr (NatpyHasDunderRepr<T>) {
        return natpy_str_utf8(self->__repr__());
    } else {
        return self->NatPy::rt::object::natpy_default_str_utf8();
    }
}

// `super().__str__()` / `super().__repr__()` where no class above declares one: BaseException's text for an exception,
// else `object`'s, whose `__str__` is the object's own `repr()`.
template <typename T>
std::string natpy_super_str_utf8(T* self) {
    if constexpr (std::is_base_of_v<Exception, T>) {
        return natpy_exception_str_utf8(static_cast<Exception*>(self));
    } else {
        return self->natpy_dynamic_repr_utf8();
    }
}
template <typename T>
std::string natpy_super_repr_utf8(T* self) {
    if constexpr (std::is_base_of_v<Exception, T>) {
        return natpy_exception_repr_utf8(static_cast<Exception*>(self));
    } else {
        return self->NatPy::rt::object::natpy_default_repr_utf8();
    }
}

// ---- @value_type dataclasses (flat structs, no `object` base) -------------
//
// Also covers a compiled enum value (value-vs-reference.md §7): an enum's
// nested `type` descriptor gives it `s__class__()` too, and its own
// compiler-emitted `__repr__`/`__str__` (when present) are picked up by the
// `NatpyHasDunderRepr`/`NatpyHasDunderStr` branch below exactly like a
// hand-written dataclass `__repr__`.

template <typename T>
    requires NatpyCompiledValueType<T>
std::string natpy_repr_utf8(const T& v) {
    // `const_cast`: compiler-emitted methods are never const-qualified (see
    // NatpyHasDunderRepr's own note), and a value type is taken by const
    // reference here purely to avoid a copy.
    if constexpr (NatpyHasDunderRepr<T>) {
        return natpy_str_utf8(const_cast<T&>(v).__repr__());
    } else {
        return "<" + natpy_qualified_type_name(T::s__class__()) + " object>";
    }
}

template <typename T>
    requires NatpyCompiledValueType<T>
std::string natpy_str_utf8(const T& v) {
    if constexpr (NatpyHasDunderStr<T>) {
        return natpy_str_utf8(const_cast<T&>(v).__str__());
    } else {
        return natpy_repr_utf8(v);
    }
}

// `type(f)` of a callable: a function's name, a closure and a `Callable` alike.
template <typename F>
Ref<type> natpy_callable_class(const F& f) {
    if constexpr (requires { f.natpy_identity(); }) {
        if (f.natpy_identity().kind == NatpyCallableIdentity::Kind::Bound) return natpy_method_class();
    }
    return natpy_function_class();
}

// `f == g` of two functions or lambdas named directly, whose C++ types may differ. A lambda equals its own copy only.
template <typename F, typename G>
bool natpy_same_function(const F&, const G&) {
    return std::is_same_v<F, G>;
}
template <typename R, typename... A, typename Q, typename... B>
bool natpy_same_function(R (&f)(A...), Q (&g)(B...)) {
    return reinterpret_cast<const void*>(&f) == reinterpret_cast<const void*>(&g);
}

// A callable: what it is and where, as CPython writes it, without a name, which a C++ function does not carry.
inline std::string natpy_callable_repr(const NatpyCallableIdentity& id) {
    if (id.kind == NatpyCallableIdentity::Kind::None) return "<function <lambda>>";
    char text[48];
    std::snprintf(text, sizeof(text), "<%s at 0x%llx>",
                  id.kind == NatpyCallableIdentity::Kind::Plain ? "function" : "bound method",
                  static_cast<unsigned long long>(id.a));
    return text;
}
template <typename R, typename... A>
std::string natpy_repr_utf8(const Function<R(A...)>& f) {
    return f ? natpy_callable_repr(f.natpy_identity()) : "None";
}
template <typename R, typename... A>
std::string natpy_repr_utf8(R (*f)(A...)) {
    return natpy_repr_utf8(Function<R(A...)>(f));
}
template <typename R, typename... A>
std::string natpy_repr_utf8(R (*f)(A...) noexcept) {
    return natpy_repr_utf8(Function<R(A...)>(f));
}

// A value struct with no `s__class__()` at all -- a raw C++ type reached
// through cpp-glue.md's primitives, not a genuine NatPy-compiled class --
// has no class-name text to report, so it gets the same generic "<object>"
// placeholder a boxed, unformattable value falls back to (see
// `natpy_boxed_repr_utf8` below). No separate `natpy_str_utf8` overload is
// needed: the generic str() fallback at the bottom of this file already
// routes any type without its own str/repr split through this repr.
template <typename T>
    requires NatpyValueStruct<T> && (!NatpyCompiledValueType<T>) && (!natpy_is_function_v<T>)
std::string natpy_repr_utf8(const T& v) {
    if constexpr (NatpyHasDunderRepr<T>) {
        T copy = v;
        return natpy_str_utf8(copy.__repr__());
    } else {
        return "<object>";
    }
}

// ---- Boxed<T> (the object-typed view of a value) -------------------------
//
// Definitions for the two helpers declared alongside `Boxed<T>` in the
// backend headers. The guard keeps `Boxed<T>` instantiable for a `T` this
// file has no formatting for at all -- a `Callable` (`std::function`), or a
// raw C++ type reached through cpp-glue.md's primitives. Without it, every
// `natpy_box()` of such a value would be a hard error rather than merely an
// unformattable one, because a class template's virtual members are
// instantiated together with the class whether or not anything calls them.
//
// BOTH helpers probe `natpy_repr_utf8`, never `natpy_str_utf8`: the latter
// has an unconstrained generic fallback (below) that accepts any `T` and
// then fails *inside its own body* on the very same missing
// `natpy_repr_utf8`, so probing it would always report "formattable" and
// defeat the guard entirely. Every `natpy_str_utf8` overload bottoms out in
// a `natpy_repr_utf8` for the same `T`, so repr's viability is the correct
// predicate for both.

template <typename T>
concept NatpyFormattable = requires(const T& v) { natpy_repr_utf8(v); };

template <typename T>
std::string natpy_boxed_repr_utf8(const T& v) {
    if constexpr (NatpyFormattable<T>) {
        return natpy_repr_utf8(v);
    } else {
        return "<object>";
    }
}

template <typename T>
std::string natpy_boxed_str_utf8(const T& v) {
    if constexpr (NatpyFormattable<T>) {
        return natpy_str_utf8(v);
    } else {
        return "<object>";
    }
}

// ---- generic str() fallback: everything without its own str/repr split --

template <typename T>
std::string natpy_str_utf8(const T& v) {
    return natpy_repr_utf8(v);
}

// ---- Ref<str>-returning public API -----------------------------------
//
// Generic templates rather than per-type overloads: `T` is always a
// dependent name here, so the `natpy_repr_utf8(v)`/`natpy_str_utf8(v)` call
// (and the `natpy_make_ref<str>(...)` wrapping its result) is a dependent
// expression, deferring `str`'s completeness requirement to this
// template's instantiation point rather than repr.h's own parse point.

// An IntEnum/StrEnum member, which is a plain `int`/`str` in C++ (value-vs-reference.md §7), beside the function that
// writes its `repr()`.
template <typename T, typename R>
struct NatpyEnumMember {
    T value;
    R repr;
    NatpyEnumMember(T v, R r) : value(std::move(v)), repr(r) {}
};
template <typename T, typename R>
std::string natpy_repr_utf8(const NatpyEnumMember<T, R>& m) {
    if constexpr (requires { m.value.value(); }) {
        return m.value.has_value() ? std::string(m.repr(*m.value)->bytes()) : "None";
    } else if constexpr (is_nullable_ref<T>::value) {
        return m.value.is_none() ? "None" : std::string(m.repr(m.value.unwrap())->bytes());
    } else {
        return std::string(m.repr(m.value)->bytes());
    }
}

template <typename T>
Ref<NatPy::builtins::str> natpy_repr(const T& v) {
    return natpy_make_ref<NatPy::builtins::str>(natpy_repr_utf8(v));
}

template <typename T>
Ref<NatPy::builtins::str> natpy_str(const T& v) {
    if constexpr (std::is_same_v<T, int64_t>) {
        using S = std::conditional_t<sizeof(T) != 0, NatPy::builtins::str, void>;  // complete where this is instantiated
        if (v >= 0 && v <= 9) return S::_natpy_byte('0' + v);
    }
    return natpy_make_ref<NatPy::builtins::str>(natpy_str_utf8(v));
}

// `int(s or 0)` and `float(s or 0)`: of an object that is a str or a number.
template <typename R, typename Parse, typename Whole>
R natpy_parse_object(const Ref<object>& v, Parse parse, Whole whole) {
    object* const o = natpy_view_target_or_null(v.get());
    if (auto* i = natpy_try_cast<Boxed<int64_t>>(o)) return static_cast<R>(i->value);
    if (auto* d = natpy_try_cast<Boxed<double>>(o)) return whole(d->value);
    if (auto* b = natpy_try_cast<Boxed<bool>>(o)) return static_cast<R>(b->value);
    return parse(o->natpy_dynamic_str_utf8());
}
inline int64_t natpy_parse_int(const Ref<object>& v) {
    return natpy_parse_object<int64_t>(
        v, [](std::string_view s) { return natpy_parse_int(s); }, [](double d) { return natpy_float_to_int(d); });
}
inline double natpy_parse_float(const Ref<object>& v) {
    return natpy_parse_object<double>(
        v, [](std::string_view s) { return natpy_parse_float(s); }, [](double d) { return d; });
}

// The containers this thread is rendering, each inside the one before: one that contains itself prints as `...` there.
class NatpyReprGuard {
public:
    explicit NatpyReprGuard(const void* of) noexcept : of_(of), outer_(innermost_) {
        for (const NatpyReprGuard* g = outer_; g != nullptr && !inside_itself_; g = g->outer_) inside_itself_ = g->of_ == of;
        innermost_ = this;
    }
    ~NatpyReprGuard() { innermost_ = outer_; }
    NatpyReprGuard(const NatpyReprGuard&) = delete;
    NatpyReprGuard& operator=(const NatpyReprGuard&) = delete;
    bool inside_itself() const noexcept { return inside_itself_; }

private:
    const void* of_;
    const NatpyReprGuard* outer_;
    bool inside_itself_ = false;
    // natpy-state: one per image is enough, since an object's `__repr__` always runs in the image of its vtable.
    static inline thread_local const NatpyReprGuard* innermost_ = nullptr;
};

// `@dataclass`'s synthesized `__repr__` (classes-inheritance.md §5a): `Name(f1=<repr>, ...)`,
// named after the instance's dynamic class, as CPython's reads `self.__class__`.
template <typename Self, typename... Ts>
Ref<NatPy::builtins::str> natpy_dataclass_repr(Self* self, std::initializer_list<const char*> names,
                                               const Ts&... fields) {
    std::string out;
    const NatpyReprGuard guard(self);
    if constexpr (std::is_base_of_v<object, Self>) {
        if (guard.inside_itself()) return natpy_make_ref<NatPy::builtins::str>(std::string("..."));
        out = std::string(self->__class__()->__name__);
    } else {
        out = std::string(Self::s__class__()->__name__);
    }
    out += '(';
    const char* const* name = names.begin();
    bool first = true;
    auto append = [&](const auto& v) {
        if (!first) out += ", ";
        first = false;
        out += *name++;
        out += '=';
        out += natpy_repr_utf8(v);
    };
    (append(fields), ...);
    out += ')';
    return natpy_make_ref<NatPy::builtins::str>(std::move(out));
}

// ---- ord() / chr() ---------------------------------------------------------
//
// Leaf intrinsics (checker.cpp/emit_source.cpp, same tier as hash()/abs()).
// `natpy_ord` takes the `Ref<str>` handle directly (matching how `natpy_hash`
// above takes its argument through PythonHasher's own `Ref<T>`-aware
// dispatch) -- constrained on a `->bytes()`-shaped handle rather than naming
// `str` directly, so it stays usable wherever this header's other
// UTF-8-generic templates are; `natpy_chr` defers `str`'s completeness the
// same way `natpy_repr`/`natpy_str` above do.

template <typename T>
concept NatpyHasArrowBytes = requires(T& t) {
    { t->bytes() } -> std::convertible_to<std::string_view>;
};

template <NatpyHasArrowBytes T>
int64_t natpy_ord(const T& s) {
    if (s->length() != 1) [[unlikely]] {
        natpy_throw_type_error("ord() expected a character, but string of length " + std::to_string(s->length()) + " found");
    }
    return static_cast<int64_t>(utf8_decode_codepoint(s->bytes()));
}

template <typename T = NatPy::builtins::str>
Ref<NatPy::builtins::str> natpy_chr(int64_t codepoint) {
    if (codepoint < 0 || codepoint > 0x10FFFF) [[unlikely]] natpy_throw_value_error("chr() arg not in range(0x110000)");
    return T::natpy_character(utf8_encode_codepoint(static_cast<uint32_t>(codepoint)));
}

// `Color(v)` with no member of that value.
template <typename T>
[[noreturn]] NATPY_RT_COLD_NOINLINE void natpy_throw_not_a_member(const T& v, const char* enum_name) {
    natpy_throw_value_error(natpy_repr_utf8(v) + " is not a valid " + enum_name);
}

// ---- print() --------------------------------------------------------------
//
// `natpy_print_one` takes its argument through its own template parameter
// (rather than `natpy_print` building a `std::vector<Ref<str>>` of the
// results up front) so that `natpy_str(v)->bytes()` stays a dependent
// expression -- a fixed, non-dependent `Ref<builtins::str>` local would
// force the compiler to instantiate `Ref<str>`'s special members (and thus
// require `str` complete) at repr.h's own parse point instead of at the
// real call site.
//
// Output goes through `<stdio.h>`'s `stdout`, not `std::cout`: `<iostream>`
// is by far the heaviest header the runtime would otherwise pull into every
// generated translation unit (it drags <ostream>/<locale>/<sstream>/<print>
// along with it, ~14k preprocessed lines), and these three lines were its
// only use anywhere in the runtime. `stdout` is also what CPython itself
// writes through, so interleaving `print()` with `os.write(1, ...)` keeps
// the ordering a Python programmer expects.
//
// `fwrite(data, 1, size, ...)`, not `fputs`: the buffer can carry an
// embedded NUL (a Python string legally does), which `fputs` would stop at,
// while `fwrite` copies exactly `size` bytes regardless of content.
template <typename T>
void natpy_print_one(const T& v, std::string_view sep, bool& first) {
    if (!first && !sep.empty()) std::fwrite(sep.data(), 1, sep.size(), stdout);
    first = false;
    // `s` is kept alive as a named local for the whole call: `bytes()`
    // returns a view into its storage, which would dangle if the Ref<str>
    // were only a temporary in the same expression as the `fwrite` below.
    auto s = natpy_str(v);
    std::string_view sv = s->bytes();
    if (!sv.empty()) std::fwrite(sv.data(), 1, sv.size(), stdout);
}

// `print(*src)`: the items of a fixed tuple, a list or a `tuple[T, ...]`, each printed as an argument of its own.
template <typename S>
struct NatpySpread {
    S src;
};
template <typename S>
NatpySpread<S> natpy_spread(S src) {
    return {std::move(src)};
}
template <typename S>
void natpy_print_one(const NatpySpread<S>& v, std::string_view sep, bool& first) {
    if constexpr (natpy_is_std_tuple_v<S>) {
        std::apply([&](const auto&... item) { (natpy_print_one(item, sep, first), ...); }, v.src);
    } else {
        for (const auto& item : *v.src) natpy_print_one(natpy_element_value(item), sep, first);
    }
}

template <typename... Args>
void natpy_print(const Args&... args) {
    bool first = true;
    (natpy_print_one(args, " ", first), ...);
    std::fputc('\n', stdout);
}

// `print(..., sep=, end=, flush=)`: a `str`, or None (nullptr) for the default separator/terminator.
inline std::string natpy_print_text(std::nullptr_t, const char* fallback) { return fallback; }
template <typename T>
std::string natpy_print_text(const Ref<T>& v, const char*) {
    return std::string(v->bytes());
}
template <typename T>
std::string natpy_print_text(const NullableRef<T>& v, const char* fallback) {
    return v ? std::string(v->bytes()) : std::string(fallback);
}

template <typename Sep, typename End, typename... Args>
void natpy_print_ex(const Sep& sep, const End& end, bool flush, const Args&... args) {
    const std::string sep_text = natpy_print_text(sep, " ");
    const std::string end_text = natpy_print_text(end, "\n");
    bool first = true;
    (natpy_print_one(args, sep_text, first), ...);
    if (!end_text.empty()) std::fwrite(end_text.data(), 1, end_text.size(), stdout);
    if (flush) std::fflush(stdout);
}


} // namespace rt
} // namespace NatPy

