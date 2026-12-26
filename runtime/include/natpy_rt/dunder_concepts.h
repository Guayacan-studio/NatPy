#pragma once

// Compile-time detection of a compiled type's `__hash__`/`__eq__`/`__lt__`
// methods -- the sibling mechanism to repr.h's `NatpyHasDunderRepr`/
// `NatpyHasDunderStr` concepts, used by `PythonHasher`/`PythonEquator`/
// `PythonLess` (collections.h) to decide whether to dispatch via the dunder
// or fall back to a sensible default (identity for eq/hash, a TypeError
// for ordering).
//
// Deliberately its own header, not folded into repr.h: repr.h includes
// collections.h (for container repr helpers), so collections.h cannot
// include repr.h back without a cycle. This header only depends on
// object.h, so both repr.h and collections.h can include it freely.

#include <concepts>
#include <cstdint>
#include <functional>
#include <optional>
#include <string>
#include <tuple>
#include <type_traits>

#include "detail/exception_fwd.h"
#include "object.h"
// Pulled in for the unary operator glue below (NullPointerException's null
// check) -- exceptions.h already includes object.h itself (see its own
// top-of-file note on why it's the one that includes the other, not the
// reverse), so this does not introduce a cycle.
#include "exceptions.h"

namespace NatPy {
namespace rt {

// The wrapper shapes that already have their own dedicated
// `PythonHasher`/`PythonEquator`/`natpy_repr_u32` overloads (collections.h,
// repr.h). They are C++ class types that are not `object`-derived, exactly
// like a `@value_type` dataclass struct, so `NatpyValueStruct` below has to
// exclude them explicitly or the generic value-struct dispatch would be a
// second viable candidate for them wherever partial ordering doesn't
// already settle it (a dependent call inside another template in those
// headers, where ADL cannot reach `NatPy::rt` for a `std::tuple`/
// `std::optional` argument).
template <typename T>
struct NatpyIsRtWrapper : std::false_type {};
template <typename T>
struct NatpyIsRtWrapper<Ref<T>> : std::true_type {};
template <typename T>
struct NatpyIsRtWrapper<NullableRef<T>> : std::true_type {};
template <typename T>
struct NatpyIsRtWrapper<std::optional<T>> : std::true_type {};
template <typename... Ts>
struct NatpyIsRtWrapper<std::tuple<Ts...>> : std::true_type {};
template <typename C, typename Tr, typename A>
struct NatpyIsRtWrapper<std::basic_string<C, Tr, A>> : std::true_type {};

// A `@value_type` dataclass instance held by value: a flat C++ struct that
// does *not* inherit `object` and is none of the wrapper shapes above
// (value-vs-reference.md §2). Such a type reaches the RT's generic
// machinery whenever it is used as a collection element -- a `list[Point]`
// is a flat array of `Point` structs (value-vs-reference.md §5), and
// `list<T>`/`dict<K, V>` are polymorphic class templates whose virtual
// methods (`__contains__`, `count`/`index`, `__repr__`, ...) are all
// implicitly instantiated together, for every `T`, to build the vtable --
// so every dispatcher a container body mentions needs an overload that
// accepts one.
template <typename T>
concept NatpyValueStruct = std::is_class_v<T> && !std::is_base_of_v<object, T> && !NatpyIsRtWrapper<T>::value;

// `T&`, not `const T&` -- see repr.h's NatpyHasDunderRepr for the full
// rationale: compiler-emitted user methods (emit_header.cpp) are never
// const-qualified, so a const-qualified requires-expression would SFINAE
// these away even when the method is genuinely present.
template <typename T>
concept NatpyHasDunderHash = requires(T& t) {
    { t.__hash__() } -> std::convertible_to<int64_t>;
};

// `bool(obj)`/`if obj:`/`while obj:` dispatch (dunder-methods.md §3): a
// user-authored `__bool__(self) -> bool` method. Like `__hash__` above, this
// has no C++ operator token of its own (unlike `__eq__`/`__lt__`/...), so
// it's detected via a literal method-name probe, not an operator-call one --
// and stays unrenamed by cpp_method_name (emit_header.cpp), same as
// `__hash__`/`__len__`/`__abs__`. `T&`, not `const T&`, for the same reason
// as `NatpyHasDunderHash` above.
template <typename T>
concept NatpyHasDunderBool = requires(T& t) {
    { t.__bool__() } -> std::convertible_to<bool>;
};

// `__len__(self) -> int`, the truth-test fallback of a class with no `__bool__` of its own
// (CPython's rule): detected by the same literal method-name probe.
template <typename T>
concept NatpyHasDunderLen = requires(T& t) {
    { t.__len__() } -> std::convertible_to<int64_t>;
};

// A user-authored `__eq__(self, other) -> bool` lowers to a member
// `operator==` (not a literal `__eq__` method -- see mapping-tables.md and
// emit_header.cpp's `cpp_method_name`), taking the same class by
// `Ref<T>` (codegen's ordinary by-value reference-type argument-passing
// rule -- value-vs-reference.md). Detected here via an explicit
// `t.operator==(other)` call, not a bare `t == other`, so this only matches
// a *member* operator== that T itself declares -- it does not accidentally
// pick up an unrelated free/global `operator==` overload.
template <typename T>
concept NatpyHasDunderEq = requires(T& t, const Ref<T>& other) {
    { natpy_call_eq(t, other) } -> std::convertible_to<bool>;
};

// A user-authored `__lt__`/`__le__`/`__gt__`/`__ge__(self, other) -> bool`
// each lowers to its own member `operator<`/`operator<=`/`operator>`/
// `operator>=`. None is derived from another, as in CPython; the operators below
// ask the right operand for the reflected one. Detected via an explicit
// `t.operator OP (other)` call so only a member `T` itself declares is matched. Each is called through `natpy_call_eq` and
// its siblings (type_info.h), which also serve a parameter that admits None.
template <typename T>
concept NatpyHasDunderLt = requires(T& t, const Ref<T>& other) {
    { natpy_call_lt(t, other) } -> std::convertible_to<bool>;
};
template <typename T>
concept NatpyHasDunderLe = requires(T& t, const Ref<T>& other) {
    { natpy_call_le(t, other) } -> std::convertible_to<bool>;
};
template <typename T>
concept NatpyHasDunderGt = requires(T& t, const Ref<T>& other) {
    { natpy_call_gt(t, other) } -> std::convertible_to<bool>;
};
template <typename T>
concept NatpyHasDunderGe = requires(T& t, const Ref<T>& other) {
    { natpy_call_ge(t, other) } -> std::convertible_to<bool>;
};

// A value-category type that carries both a compiled `__hash__` and a
// by-value `==`, i.e. one usable as a dict/set key (or a list element) as
// itself, never through a `Ref<T>` handle. Compiled enum values are the case
// that exists today (value-vs-reference.md §7): flat structs whose emitted
// `__hash__` plus defaulted `operator<=>` make them hashable and comparable
// directly. PythonHasher/PythonEquator (collections.h) use this to dispatch
// by value -- their `Ref<T>` overloads cannot match a bare struct, and a
// value type never satisfies this concept by accident, since a `Ref<T>` has
// no `__hash__` member of its own.
template <typename T>
concept NatpyHashableValue = NatpyHasDunderHash<T> && requires(const T& a, const T& b) {
    { a == b } -> std::convertible_to<bool>;
};

// `lhs OP rhs` where neither operand's static class defines the ordering (collections.h).
bool natpy_dynamic_order(object* lhs, object* rhs, const char* op);

// The generic `Ref<T> == Ref<T>` / `!=` / `<` / `<=` / `>` / `>=` family:
// each dispatches to `T`'s own matching dunder (see the concepts above)
// when `T` declares one, an ordering then to the right operand's reflected one
// (`a > b` is `b.__lt__(a)`). With none, `==` is what the objects' own classes say, identity by default, and an ordering
// compares two numbers or two strings held as `object` and raises CPython's `TypeError` for anything else. `!=` is the one derived pair (from `==`), matching CPython's own
// default `object.__ne__` (`not __eq__`) when a class doesn't declare its
// own `__ne__`. Where a subclass of `T` declares the dunder the right operand answers with (`natpy_redefined_below`), that
// operand is asked first when its class derives from the left one's.
//
// Used by two call sites: (1) the mixed NullableRef<T>/Ref<T> `==`/`!=`
// overloads above (object.h), which need *some* generic `Ref<T> == Ref<T>`
// to delegate to for an arbitrary reference `T`; (2) emit_source.cpp's
// Compare-node codegen, which upcasts both operands of a reference-class
// `==`/`!=`/`<`/`<=`/`>`/`>=` to their common ancestor type (checker.cpp's
// type_of_compare -- a compile-time error if no common ancestor exists) and
// then emits a plain `lhs OP rhs`, landing here.
//
// Plain function templates, so a same-module, more-specific non-template
// overload (e.g. `Ref<str>`'s friend content/ordering operators in
// builtins.py) is preferred by overload resolution wherever both are
// viable -- these generic versions only apply when nothing more specific
// exists.
template <typename T>
bool operator==(const Ref<T>& lhs, const Ref<T>& rhs) {
    constexpr bool below = (natpy_below<T>() & NATPY_BELOW_EQ) != 0;
    if constexpr (below) {
        if (const int answer = natpy_right_first_compare(lhs.get(), rhs.get(), NATPY_BELOW_EQ); answer >= 0) return answer != 0;
    }
    if constexpr (NatpyHasDunderEq<T>) {
        return natpy_call_eq(*lhs.get(), rhs);
    } else {
        if (lhs.operator->() == rhs.operator->()) return true;
        if (!lhs || !rhs) return false;
        // The default `__eq__` leaves the answer to the right operand.
        if constexpr (std::is_same_v<T, object>) return natpy_objects_eq(lhs.get(), rhs.get());
        if (lhs->natpy_dynamic_eq(rhs.operator->())) return true;
        if constexpr (below) return rhs->natpy_dynamic_eq(lhs.operator->());
        else return false;
    }
}
template <typename T>
bool operator!=(const Ref<T>& lhs, const Ref<T>& rhs) {
    if constexpr (std::is_same_v<T, object> || (natpy_below<T>() & NATPY_BELOW_NE) != 0) {
        object* const l = lhs.get();
        object* const r = rhs.get();
        int answer = natpy_right_first_compare(l, r, NATPY_BELOW_NE);
        if (answer < 0) answer = natpy_own_compare(l, r, NATPY_BELOW_NE);
        if (answer >= 0) return answer != 0;
    } else if constexpr (requires { { natpy_call_ne(*lhs.get(), rhs) } -> std::same_as<bool>; }) {
        return natpy_call_ne(*lhs.get(), rhs);
    }
    return !(lhs == rhs);
}
// Asked where the other operand turned out to be None. Neither side is an instance of the other's class.
template <typename T>
concept NatpyEqTakesNone = requires(T& t) {
    { t.operator==(nullptr) } -> std::same_as<bool>;
};
template <typename T>
bool natpy_equals_none(const Ref<T>& x) {
    if constexpr (NatpyEqTakesNone<T>) {
        return x->operator==(nullptr);
    } else if constexpr (std::is_same_v<T, object> || (natpy_below<T>() & NATPY_BELOW_EQ) != 0) {
        return x->natpy_dynamic_eq(nullptr);
    } else {
        return false;
    }
}
template <typename T>
bool natpy_differs_from_none(const Ref<T>& x) {
    if constexpr (requires { { x->operator!=(nullptr) } -> std::same_as<bool>; }) {
        return x->operator!=(nullptr);
    } else {
        return !natpy_equals_none(x);
    }
}
template <typename T>
bool operator<(const Ref<T>& lhs, const Ref<T>& rhs) {
    if constexpr ((natpy_below<T>() & NATPY_BELOW_GT) != 0) {
        if (const int answer = natpy_right_first_compare(lhs.get(), rhs.get(), NATPY_BELOW_GT); answer >= 0) return answer != 0;
    }
    if constexpr (NatpyHasDunderLt<T>) {
        return natpy_call_lt(*lhs.get(), rhs);
    } else {
        if constexpr ((natpy_below<T>() & NATPY_BELOW_LT) != 0) {
            if (const int answer = natpy_own_compare(lhs.get(), rhs.get(), NATPY_BELOW_LT); answer >= 0) return answer != 0;
        }
        if constexpr (NatpyHasDunderGt<T>) {
            return natpy_call_gt(*rhs.get(), lhs);
        } else {
            if constexpr ((natpy_below<T>() & NATPY_BELOW_GT) != 0) {
                if (const int answer = natpy_own_compare(rhs.get(), lhs.get(), NATPY_BELOW_GT); answer >= 0) return answer != 0;
            }
            return natpy_dynamic_order(lhs.get(), rhs.get(), "<");
        }
    }
}
template <typename T>
bool operator<=(const Ref<T>& lhs, const Ref<T>& rhs) {
    if constexpr ((natpy_below<T>() & NATPY_BELOW_GE) != 0) {
        if (const int answer = natpy_right_first_compare(lhs.get(), rhs.get(), NATPY_BELOW_GE); answer >= 0) return answer != 0;
    }
    if constexpr (NatpyHasDunderLe<T>) {
        return natpy_call_le(*lhs.get(), rhs);
    } else {
        if constexpr ((natpy_below<T>() & NATPY_BELOW_LE) != 0) {
            if (const int answer = natpy_own_compare(lhs.get(), rhs.get(), NATPY_BELOW_LE); answer >= 0) return answer != 0;
        }
        if constexpr (NatpyHasDunderGe<T>) {
            return natpy_call_ge(*rhs.get(), lhs);
        } else {
            if constexpr ((natpy_below<T>() & NATPY_BELOW_GE) != 0) {
                if (const int answer = natpy_own_compare(rhs.get(), lhs.get(), NATPY_BELOW_GE); answer >= 0) return answer != 0;
            }
            return natpy_dynamic_order(lhs.get(), rhs.get(), "<=");
        }
    }
}
template <typename T>
bool operator>(const Ref<T>& lhs, const Ref<T>& rhs) {
    if constexpr ((natpy_below<T>() & NATPY_BELOW_LT) != 0) {
        if (const int answer = natpy_right_first_compare(lhs.get(), rhs.get(), NATPY_BELOW_LT); answer >= 0) return answer != 0;
    }
    if constexpr (NatpyHasDunderGt<T>) {
        return natpy_call_gt(*lhs.get(), rhs);
    } else {
        if constexpr ((natpy_below<T>() & NATPY_BELOW_GT) != 0) {
            if (const int answer = natpy_own_compare(lhs.get(), rhs.get(), NATPY_BELOW_GT); answer >= 0) return answer != 0;
        }
        if constexpr (NatpyHasDunderLt<T>) {
            return natpy_call_lt(*rhs.get(), lhs);
        } else {
            if constexpr ((natpy_below<T>() & NATPY_BELOW_LT) != 0) {
                if (const int answer = natpy_own_compare(rhs.get(), lhs.get(), NATPY_BELOW_LT); answer >= 0) return answer != 0;
            }
            return natpy_dynamic_order(lhs.get(), rhs.get(), ">");
        }
    }
}
template <typename T>
bool operator>=(const Ref<T>& lhs, const Ref<T>& rhs) {
    if constexpr ((natpy_below<T>() & NATPY_BELOW_LE) != 0) {
        if (const int answer = natpy_right_first_compare(lhs.get(), rhs.get(), NATPY_BELOW_LE); answer >= 0) return answer != 0;
    }
    if constexpr (NatpyHasDunderGe<T>) {
        return natpy_call_ge(*lhs.get(), rhs);
    } else {
        if constexpr ((natpy_below<T>() & NATPY_BELOW_GE) != 0) {
            if (const int answer = natpy_own_compare(lhs.get(), rhs.get(), NATPY_BELOW_GE); answer >= 0) return answer != 0;
        }
        if constexpr (NatpyHasDunderLe<T>) {
            return natpy_call_le(*rhs.get(), lhs);
        } else {
            if constexpr ((natpy_below<T>() & NATPY_BELOW_LE) != 0) {
                if (const int answer = natpy_own_compare(rhs.get(), lhs.get(), NATPY_BELOW_LE); answer >= 0) return answer != 0;
            }
            return natpy_dynamic_order(lhs.get(), rhs.get(), ">=");
        }
    }
}
// `x < 3` in a generic body, where `x` is of a type parameter: codegen calls the dunder by name only where it knows the
// class. The other way round, `3 < x` is `x.__gt__(3)`.
template <typename T, typename U>
    requires (!std::same_as<U, Ref<T>>) && requires(T& t, const U& u) { { t.operator<(u) } -> std::same_as<bool>; }
bool operator<(const Ref<T>& lhs, const U& rhs) {
    return lhs->operator<(rhs);
}
template <typename T, typename U>
    requires (!std::same_as<U, Ref<T>>) && requires(T& t, const U& u) { { t.operator<=(u) } -> std::same_as<bool>; }
bool operator<=(const Ref<T>& lhs, const U& rhs) {
    return lhs->operator<=(rhs);
}
template <typename T, typename U>
    requires (!std::same_as<U, Ref<T>>) && requires(T& t, const U& u) { { t.operator>(u) } -> std::same_as<bool>; }
bool operator>(const Ref<T>& lhs, const U& rhs) {
    return lhs->operator>(rhs);
}
template <typename T, typename U>
    requires (!std::same_as<U, Ref<T>>) && requires(T& t, const U& u) { { t.operator>=(u) } -> std::same_as<bool>; }
bool operator>=(const Ref<T>& lhs, const U& rhs) {
    return lhs->operator>=(rhs);
}
template <typename U, typename T>
    requires std::is_arithmetic_v<U> && requires(T& t, U u) { { t.operator>(u) } -> std::same_as<bool>; }
bool operator<(U lhs, const Ref<T>& rhs) {
    return rhs->operator>(lhs);
}
template <typename U, typename T>
    requires std::is_arithmetic_v<U> && requires(T& t, U u) { { t.operator>=(u) } -> std::same_as<bool>; }
bool operator<=(U lhs, const Ref<T>& rhs) {
    return rhs->operator>=(lhs);
}
template <typename U, typename T>
    requires std::is_arithmetic_v<U> && requires(T& t, U u) { { t.operator<(u) } -> std::same_as<bool>; }
bool operator>(U lhs, const Ref<T>& rhs) {
    return rhs->operator<(lhs);
}
template <typename U, typename T>
    requires std::is_arithmetic_v<U> && requires(T& t, U u) { { t.operator<=(u) } -> std::same_as<bool>; }
bool operator>=(U lhs, const Ref<T>& rhs) {
    return rhs->operator<=(lhs);
}

// Unary `__neg__`/`__invert__`/`__pos__` dispatch for reference types
// (operators-dunders.md §1, dunder-methods.md §3/§6): checker.cpp's
// type_of_unaryop resolves `-x`/`~x`/`+x` against a class's `__neg__`/
// `__invert__`/`__pos__` method, and cpp_method_name (emit_header.cpp)
// renames each to a literal member `operator-`/`operator~`/`operator+` on
// the *compiled class* `T` itself -- a real, single-argument-less C++
// member operator, not an `*_impl`-renamed one like the binary arithmetic
// glue above. That member is reachable as `t.operator-()` where `t` is a
// `T&`, but `emit_unaryop` (emit_source.cpp) always operates on the `Ref<T>`
// handle -- `-ref_t`/`~ref_t`/`+ref_t` -- and `Ref<T>` itself declares no
// unary operators (only `operator->`/`operator bool`), so without a free
// bridge here `-x` on a reference-typed `x` does not compile at all (this was
// untested before Phase 0: the only `__neg__` fixture was a `@value_type`,
// which has a *real* member `operator-` invoked directly by value, no bridge
// needed). Plain function templates -- not member operators -- matching the
// comparison operators above, so a more-specific overload elsewhere would
// still win; gated by the matching `NatpyHasDunderX` concept so a reference
// type with no such dunder gets a clean "no matching operator" error at the
// call site instead of silently participating in overload resolution.
template <typename T>
concept NatpyHasDunderNeg = requires(T& t) {
    t.operator-();
};
template <typename T>
concept NatpyHasDunderInvert = requires(T& t) {
    t.operator~();
};
template <typename T>
concept NatpyHasDunderPos = requires(T& t) {
    t.operator+();
};

template <typename T>
    requires NatpyHasDunderNeg<T>
auto operator-(const Ref<T>& self) {
    if (!self) natpy_raise(natpy_make_ref<NullPointerException>("unary op on None"));
    return self->operator-();
}
template <typename T>
    requires NatpyHasDunderInvert<T>
auto operator~(const Ref<T>& self) {
    if (!self) natpy_raise(natpy_make_ref<NullPointerException>("unary op on None"));
    return self->operator~();
}
template <typename T>
    requires NatpyHasDunderPos<T>
auto operator+(const Ref<T>& self) {
    if (!self) natpy_raise(natpy_make_ref<NullPointerException>("unary op on None"));
    return self->operator+();
}

// `bool(obj)` / `if obj:` / `while obj:` truthiness dispatch for a compiled
// class (dunder-methods.md §3), CPython's order: `T`'s own `__bool__` if it
// declares one, else `__len__() != 0` if it declares that, else `true` for any
// non-null reference (`object.__bool__`'s default). The choice is made at
// compile time (`if constexpr`), so a class pays for the one call it needs and
// nothing else. A plain `object` asks the class it
// holds (natpy_dynamic_truthy), and so does a class whose `__bool__` or `__len__` only a subclass declares
// (`natpy_redefined_below`, classes-inheritance.md §5e).
//
// Three overloads, mirroring the comparison-operator shape above: `Ref<T>`
// and `NullableRef<T>` (a null handle -- `None` -- is always `false`,
// checked before ever probing the concept, exactly like `Ref<T>::operator
// bool()`/`NullableRef<T>::operator bool()` already do for the plain
// non-`__bool__` case) and a `@value_type` struct held by value (no null
// state to check; value-struct methods are always emitted `const`,
// emit_header.cpp's `emit_value_struct`, so calling `v.__bool__()` through a
// `const T&` is well-formed).
// A primitive reached through a type parameter (`all[T]` over `list[int]`): nonzero is truthy.
template <typename T>
    requires std::is_arithmetic_v<T>
constexpr bool natpy_truthy(T v) {
    return v != T{};
}
template <typename T>
consteval bool natpy_truth_is_dynamic() {
    return std::is_same_v<T, object> || (natpy_below<T>() & NATPY_BELOW_TRUTH) != 0;
}
template <typename T>
bool natpy_truthy(const Ref<T>& v) {
    if (!v) return false;
    if constexpr (natpy_truth_is_dynamic<T>()) {
        return v->natpy_dynamic_truthy();
    } else if constexpr (NatpyHasDunderBool<T>) {
        return v->__bool__();
    } else if constexpr (NatpyHasDunderLen<T>) {
        return static_cast<int64_t>(v->__len__()) != 0;
    } else {
        return true;
    }
}
template <typename T>
bool natpy_truthy(const NullableRef<T>& v) {
    return !v.is_none() && natpy_truthy(v.unwrap_unchecked());
}
template <typename T>
    requires NatpyValueStruct<T>
bool natpy_truthy(const T& v) {
    if constexpr (NatpyHasDunderBool<T>) {
        return v.__bool__();
    } else if constexpr (NatpyHasDunderLen<T>) {
        return static_cast<int64_t>(v.__len__()) != 0;
    } else {
        return true;
    }
}
template <typename F>
    requires std::is_function_v<F>
constexpr bool natpy_truthy(F*) {
    return true;
}
// A `cython.pointer[T]`: true unless null, as in C.
template <typename T>
    requires(!std::is_function_v<T>)
constexpr bool natpy_truthy(T* p) {
    return p != nullptr;
}
// A callable reached through a type parameter: always truthy unless empty (None).
template <typename R, typename... Args>
bool natpy_truthy(const Function<R(Args...)>& f) {
    return static_cast<bool>(f);
}
// A nullable value (`T | None` over a primitive or value struct): None is falsy.
template <typename T>
bool natpy_truthy(const std::optional<T>& v) {
    return v.has_value() && natpy_truthy(*v);
}
// A fixed-shape tuple (tuple.md §4) is truthy iff it has any slots -- known
// from its type alone; a nullable one is also falsy when None.
template <typename... Ts>
constexpr bool natpy_truthy(const std::tuple<Ts...>&) {
    return sizeof...(Ts) > 0;
}
template <typename... Ts>
constexpr bool natpy_truthy(const std::optional<std::tuple<Ts...>>& v) {
    if constexpr (sizeof...(Ts) == 0) return false;
    else return v.has_value();
}

// An `object` holding a value is as truthy as the value.
template <typename T>
bool natpy_boxed_truthy(const T& v) {
    return natpy_truthy(v);
}

} // namespace rt
} // namespace NatPy

