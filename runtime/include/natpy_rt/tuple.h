#pragma once

// Sequence primitives over a fixed-shape `tuple[T0, ..., Tn]` (a `std::tuple`,
// docs/02-runtime-library/tuple.md §4) that need a single element type: the
// checker joins the slots' types into one `T` (their own type when they agree,
// their nearest common class, else `object`) and codegen instantiates these
// with it, each slot converted through natpy_convert_elem (a value boxed into
// an `object` element, a reference upcast, never a numeric conversion).
// Plus the unpacking helpers for a starred target (tuple.md §4a).

#include <array>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <tuple>
#include <type_traits>
#include <utility>

#include "collections.h"
#include "exceptions.h"
#include "object.h"
#include "slicing.h"

namespace NatPy {
namespace rt {

// `t * N` of a fixed tuple.
template <size_t N, typename... Ts>
auto natpy_tuple_repeat(const std::tuple<Ts...>& t) {
    return [&]<size_t... I>(std::index_sequence<I...>) {
        return std::tuple_cat((static_cast<void>(I), t)...);
    }(std::make_index_sequence<N>{});
}

// The slots of `t`, each converted to `T`: what `for x in t:` iterates.
template <typename T, typename... Us>
std::array<T, sizeof...(Us)> natpy_tuple_items(const std::tuple<Us...>& t) {
    return std::apply([](const Us&... e) { return std::array<T, sizeof...(Us)>{natpy_convert_elem<T>(e)...}; }, t);
}

// `len(t)`: the arity, with `t` itself still evaluated by the caller.
template <typename... Us>
constexpr int64_t natpy_tuple_len(const std::tuple<Us...>&) {
    return static_cast<int64_t>(sizeof...(Us));
}

// A homogeneous tuple's slots as a `std::array<E, N>` -- constexpr, so a `Final` tuple constant carries its
// array companion (`<name>__natpy_arr`) that a runtime-indexed `T[i]` reads directly (tuple.md §4).
template <typename E, typename... Us>
constexpr std::array<E, sizeof...(Us)> natpy_tuple_as_array(const std::tuple<Us...>& t) {
    return std::apply([](const Us&... e) { return std::array<E, sizeof...(Us)>{e...}; }, t);
}

// `t[i]` with an index only known at runtime: CPython's negative-index
// normalization and `IndexError: tuple index out of range`.
template <typename T, size_t I, typename Tup>
T natpy_tuple_get_converted(const Tup& t) {
    return natpy_convert_elem<T>(std::get<I>(t));
}
// The slot at runtime position `i` (already normalized and in range), converted to `T`. A small tuple is a
// chain of compares the optimizer folds and inlines (no indirect call; a known `i` is a plain load); a large
// one keeps a per-slot table of converting accessors. Either way only the selected slot is touched, so no
// copy of the whole tuple and no reference-count traffic for the handle slots that are not read.
inline constexpr size_t natpy_tuple_select_inline_max = 8;
template <typename T, typename Tup, size_t K, size_t N>
T natpy_tuple_select_slot(const Tup& t, size_t i) {
    if constexpr (K + 1 == N) {
        return natpy_tuple_get_converted<T, K, Tup>(t);  // `i` is in range: the last slot needs no compare
    } else {
        if (i == K) return natpy_tuple_get_converted<T, K, Tup>(t);
        return natpy_tuple_select_slot<T, Tup, K + 1, N>(t, i);
    }
}
template <typename T, typename Tup, size_t... I>
T natpy_tuple_getitem_at(const Tup& t, size_t i, std::index_sequence<I...>) {
    if constexpr (sizeof...(I) <= natpy_tuple_select_inline_max) {
        return natpy_tuple_select_slot<T, Tup, 0, sizeof...(I)>(t, i);
    } else {
        using Fn = T (*)(const Tup&);
        static constexpr Fn table[] = {&natpy_tuple_get_converted<T, I, Tup>...};
        return table[i](t);
    }
}
template <typename T, typename... Us>
T natpy_tuple_getitem(const std::tuple<Us...>& t, int64_t index) {
    if constexpr (sizeof...(Us) == 0) {
        natpy_throw_index_error("tuple index out of range");
    } else {
        const size_t i = natpy_normalize_and_check_index(index, sizeof...(Us), "tuple index out of range");
        return natpy_tuple_getitem_at<T>(t, i, std::index_sequence_for<Us...>{});
    }
}

// `t[i]` with `i` already proven in `[0, N)` (refcount-elision.md Phase 3d): the slot converted to `T`, without
// CPython's normalization and IndexError.
template <typename T, typename... Us>
T natpy_tuple_getitem_unchecked(const std::tuple<Us...>& t, size_t i) {
    if constexpr (sizeof...(Us) == 0) {
        natpy_throw_index_error("tuple index out of range");  // in a loop over nothing, which never gets here
    } else {
        return natpy_tuple_getitem_at<T>(t, i, std::index_sequence_for<Us...>{});
    }
}

// The same for a homogeneous tuple, whose slots all have type `E`: the slot itself, by reference, so a borrowed
// element (`Body* bi = natpy_tuple_slot<Ref<Body>>(bodies, i).operator->()`) costs no handle. Once the loop
// around it is unrolled, `i` is a constant and this is a plain `std::get<i>`.
template <typename E, typename... Us>
const E& natpy_tuple_slot(const std::tuple<Us...>& t, size_t i) {
    static_assert((std::is_same_v<E, Us> && ...), "natpy_tuple_slot needs a homogeneous tuple");
    if constexpr (sizeof...(Us) == 0) {
        natpy_throw_index_error("tuple index out of range");  // in a loop over nothing, which never gets here
    } else {
        return std::apply([i](const Us&... e) -> const E& {
            const E* slots[] = {&e...};
            return *slots[i];
        }, t);
    }
}

// `x in t`: CPython compares `x` against each slot with `==`. A slot whose own
// static type has no direct comparison with `x`'s -- or a nullable value on
// either side -- is compared through `object`, where differently-typed values
// are simply unequal.
template <typename V>
bool natpy_is_none_value(const V& v) {
    if constexpr (std::is_same_v<V, std::nullptr_t>) {
        return true;
    } else if constexpr (is_nullable_ref<V>::value) {
        return v.is_none();
    } else if constexpr (is_std_optional<V>::value) {
        return !v.has_value();
    } else {
        return false;
    }
}
template <typename V>
bool natpy_is_or_equals_none(const V& v) {
    if constexpr (is_ref<V>::value) {
        return natpy_equals_none(v);
    } else if constexpr (is_nullable_ref<V>::value) {
        return v.is_none() || natpy_equals_none(v.unwrap());
    } else {
        return natpy_is_none_value(v);
    }
}
template <typename X, typename U>
bool natpy_tuple_slot_equals(const U& slot, const X& x) {
    // A `None` on either side equals another `None`, and an object whose `__eq__` says so -- decided before overload
    // resolution could implicitly turn a bare `nullptr` into some other operand type.
    if constexpr (std::is_same_v<U, std::nullptr_t>) {
        return natpy_is_or_equals_none(x);
    } else if constexpr (std::is_same_v<X, std::nullptr_t>) {
        return natpy_is_or_equals_none(slot);
    } else if constexpr (natpy_both_integral_v<U, X>) {
        // Integers of any signedness by value (primitives.md §2.6).
        return natpy_int_eq(slot, x);
    } else if constexpr (std::is_invocable_r_v<bool, PythonEquator, const U&, const X&> &&
                         !is_std_optional<U>::value && !is_std_optional<X>::value) {
        return PythonEquator{}(slot, x);
    } else {
        NullableRef<object> a = natpy_convert_elem<NullableRef<object>>(slot);
        NullableRef<object> b = natpy_convert_elem<NullableRef<object>>(x);
        return PythonEquator{}(a, b);
    }
}
// `t.count(x)` / `t.index(x[, start[, stop]])` on a fixed tuple (05-stdlib/tuple.md §1), with
// `in`'s slot equality; start/stop clamp as Python's slice bounds do.
template <typename X, typename... Us>
int64_t natpy_tuple_count(const std::tuple<Us...>& t, const X& x) {
    int64_t n = 0;
    std::apply([&](const Us&... e) { ((n += natpy_tuple_slot_equals(e, x) ? 1 : 0), ...); }, t);
    return n;
}

template <typename X, typename... Us>
int64_t natpy_tuple_index(const std::tuple<Us...>& t, const X& x, int64_t start = 0,
                          int64_t stop = static_cast<int64_t>(sizeof...(Us))) {
    constexpr int64_t len = static_cast<int64_t>(sizeof...(Us));
    auto clamp = [](int64_t i) {
        if (i < 0) i += len;
        return i < 0 ? int64_t{0} : (i > len ? len : i);
    };
    start = clamp(start);
    stop = clamp(stop);
    int64_t found = -1;
    int64_t i = 0;
    std::apply(
        [&](const Us&... e) {
            ((found < 0 && i >= start && i < stop && natpy_tuple_slot_equals(e, x) ? (found = i, ++i) : ++i), ...);
        },
        t);
    if (found < 0) natpy_throw_value_error("tuple.index(x): x not in tuple");
    return found;
}

template <typename X, typename... Us>
bool natpy_tuple_contains(const std::tuple<Us...>& t, const X& x) {
    return std::apply([&](const Us&... e) { return (natpy_tuple_slot_equals(e, x) || ...); }, t);
}

// `*rest` over a fixed tuple: slots [Begin, End) into a fresh list of `Elem`.
template <typename ListT, typename Elem, size_t Begin, size_t End, typename Tup>
Ref<ListT> natpy_tuple_slice_list(const Tup& t) {
    auto out = natpy_make_ref<ListT>();
    [&]<size_t... I>(std::index_sequence<I...>) {
        (out->append(natpy_convert_elem<Elem>(std::get<Begin + I>(t))), ...);
    }(std::make_index_sequence<End - Begin>{});
    return out;
}

// `*rest` over a runtime-sized sequence: items [begin, end) via `get(i)`.
template <typename ListT, typename Get>
Ref<ListT> natpy_sequence_slice_list(int64_t begin, int64_t end, Get get) {
    auto out = natpy_make_ref<ListT>();
    for (int64_t i = begin; i < end; ++i) out->append(get(i));
    return out;
}

} // namespace rt
} // namespace NatPy
