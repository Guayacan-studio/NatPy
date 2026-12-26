#pragma once

// The recursive runtime half of generic variance (docs/03-semantics/
// generic-variance.md §6): `NatPy::rt::natpy_variance_convert<TTo>(expr)` converts
// one covariant/contravariant-licensed value into its target C++ shape.
// Shared verbatim by both memory-model backends -- detail/object_gc.h and
// detail/object_refcount.h each `#include` this after their own `object`,
// `Ref<T>`, `NullableRef<T>`, `Boxed<T>`/`box` are complete, since every
// case below depends on at least one of them. The checker (src/sema/
// checker.cpp, and later src/sema/variance.cpp) is the sole judge of
// *whether* a conversion is sound; this header is the sole judge of *how*
// to realize a conversion the checker already licensed -- it never
// re-derives soundness, and a shape the checker should never have licensed
// simply fails to compile (a `static_assert` with a readable message, or --
// for the one case that must never even be expressible, `NullableRef<T> ->
// Ref<T>` narrowing -- an ordinary "no matching constructor" from the
// absence of any branch that reaches it).
//
// `TTo`/`TFrom` are concrete C++ types by the time any of this
// instantiates, so every `if constexpr` branch below resolves once, at
// that one instantiation's compile time -- there is no runtime type test
// anywhere in this file.

#include "../function.h"
#include <functional>
#include <optional>
#include <tuple>
#include <type_traits>
#include <utility>

namespace NatPy {
namespace rt {

// Trait hook for a synthesized variant-generic view
// (generic-variance.md §6, emit_header.cpp's `G__variance_view`, a later
// phase). A variant generic class template `G` gets this specialized next
// to its own emission:
//
//   template <typename... A> struct natpy_variance_traits<G<A...>> {
//       static constexpr bool has_view = true;
//       template <typename... To> static Ref<G<To...>> wrap(const Ref<G<A...>>&);
//   };
//
// The unspecialized primary template below carries no `wrap`, so
// `variance_detail::view_conversion_trait` (which probes for `wrap` by
// substitution) is always `false` for a `G` with no view yet -- dispatch
// falls through to the other cases rather than hard-erroring on a missing
// specialization.
template <typename T>
struct natpy_variance_traits {
    static constexpr bool has_view = false;
};

// Forward declaration: `variance_detail::function_conversion_trait` (below)
// recurses into element conversions before this template's own definition
// is reachable, and that recursive call is not always ADL-findable (a
// primitive `TFrom`/`TTo`, e.g. `int64_t`, has no associated namespace to
// find `NatPy::rt::natpy_variance_convert` through).
template <typename TTo, typename TFrom>
TTo natpy_variance_convert(const TFrom& value);

namespace variance_detail {

// `unwrap_ref<T>::type` is `U` for `T == Ref<U>`, else `void` -- always
// well-formed, so it can be named unconditionally (not just inside a
// discarded `if constexpr` branch) to feed the `view_conversion_trait`
// probe below.
template <typename T>
struct unwrap_ref {
    using type = void;
};
template <typename T>
struct unwrap_ref<Ref<T>> {
    using type = T;
};

// `unwrap_nullable_ref<T>::type` is `U` for `T == NullableRef<U>`, else
// `void` -- same always-well-formed shape as `unwrap_ref` above, used by
// the nullable-lift branch to recover the lifted-to element type without
// relying on `NullableRef<T>` declaring its own `element_type` alias (it
// doesn't; only `Ref<T>` does, on both backends).
template <typename T>
struct unwrap_nullable_ref {
    using type = void;
};
template <typename T>
struct unwrap_nullable_ref<NullableRef<T>> {
    using type = T;
};

template <typename T>
struct is_ref : std::false_type {};
template <typename T>
struct is_ref<Ref<T>> : std::true_type {};

template <typename T>
struct is_nullable_ref : std::false_type {};
template <typename T>
struct is_nullable_ref<NullableRef<T>> : std::true_type {};

template <typename T>
struct is_optional : std::false_type {};
template <typename T>
struct is_optional<std::optional<T>> : std::true_type {
    using value_type = T;
};

template <typename T>
struct is_std_tuple : std::false_type {};
template <typename... Ts>
struct is_std_tuple<std::tuple<Ts...>> : std::true_type {};

template <typename T>
struct is_std_function : std::false_type {};
template <typename R, typename... A>
struct is_std_function<std::function<R(A...)>> : std::true_type {};
template <typename R, typename... A>
struct is_std_function<Function<R(A...)>> : std::true_type {};

// `std::function<R(A...)> -> std::function<R2(A2...)>`, same arity: an
// identical signature is a plain copy; otherwise the source callable is
// wrapped in a lambda converting each argument contravariantly (A2 -> A,
// the caller-visible parameter position) and the result covariantly
// (R -> R2). A `void` target result discards the source's; a `void` source result
// (a `-> None` callable) into a nullable target result returns `None`.
// Never selected by name-based overload resolution -- `natpy_variance_convert`
// dispatches into `apply` only after `is_std_function<TFrom>` and
// `is_std_function<TTo>` both hold, so the two packs are exactly the
// bracketed parameter lists of two already-known std::function
// instantiations, not deduced from a single ambiguous pack.
template <typename TFrom, typename TTo>
struct function_conversion_trait;

template <typename R, typename... A, typename R2, typename... A2>
struct function_conversion_trait<std::function<R(A...)>, std::function<R2(A2...)>> {
    static std::function<R2(A2...)> apply(const std::function<R(A...)>& fn) {
        return std::function<R2(A2...)>(
            [fn](A2... args) -> R2 {
                if constexpr (std::is_void_v<R2>) {
                    fn(natpy_variance_convert<A>(args)...);
                } else if constexpr (std::is_void_v<R>) {
                    fn(natpy_variance_convert<A>(args)...);
                    return R2{};  // a nullable result: `None`
                } else {
                    return natpy_variance_convert<R2>(fn(natpy_variance_convert<A>(args)...));
                }
            });
    }
};

// The same conversion between two NatPy `Callable`s (function.h), keeping the source's identity: the converted
// callable still calls, and compares as, the same function.
template <typename R, typename... A, typename R2, typename... A2>
struct function_conversion_trait<Function<R(A...)>, Function<R2(A2...)>> {
    static Function<R2(A2...)> apply(const Function<R(A...)>& fn) {
        if (!fn) return Function<R2(A2...)>();
        return Function<R2(A2...)>::natpy_with_identity(
            function_conversion_trait<std::function<R(A...)>, std::function<R2(A2...)>>::apply(fn.natpy_std()),
            fn.natpy_identity());
    }
};

// True exactly when `FromInst`/`ToInst` are both instantiations of the same
// generic class template `G` and `natpy_variance_traits<G<From...>>`
// declares a `wrap<To...>` reachable for this exact target argument list --
// i.e. a synthesized `G__variance_view` exists for this from/to pair. The
// primary template (unmatched shape, or no specialization at all) is
// `false`; only the partial specialization matching "same template, and
// `wrap<To...>` actually substitutes" carries `apply`.
template <typename FromInst, typename ToInst, typename = void>
struct view_conversion_trait : std::false_type {};

template <template <typename...> class G, typename... From, typename... To>
struct view_conversion_trait<
    G<From...>, G<To...>,
    std::void_t<decltype(natpy_variance_traits<G<From...>>::template wrap<To...>(
        std::declval<const Ref<G<From...>>&>()))>>
    : std::true_type {
    static Ref<G<To...>> apply(const Ref<G<From...>>& v) {
        return natpy_variance_traits<G<From...>>::template wrap<To...>(v);
    }
};

// Named dispatch-case predicates, one per `natpy_variance_convert` branch below --
// shared so `variance_convertible<TTo, TFrom>` (the compile-time "would some
// branch handle this pair" query used by emit_header.cpp's generated
// `requires` clause, generic-variance.md §6/§7) never drifts out of sync
// with the dispatcher's own case selection. Each predicate names exactly
// the `if constexpr` condition of its matching branch; only the identity
// case additionally short-circuits every other predicate inside
// `has_conversion_case_v`, mirroring the dispatcher checking it first.
template <typename TTo, typename TFrom>
inline constexpr bool is_identity_case_v = std::is_same_v<TTo, TFrom>;

template <typename TTo, typename TFrom>
inline constexpr bool is_view_case_v =
    view_conversion_trait<typename unwrap_ref<TFrom>::type, typename unwrap_ref<TTo>::type>::value;

template <typename TTo, typename TFrom>
inline constexpr bool is_tuple_case_v = is_std_tuple<TFrom>::value && is_std_tuple<TTo>::value;

template <typename TTo, typename TFrom>
inline constexpr bool is_function_case_v = is_std_function<TFrom>::value && is_std_function<TTo>::value;

template <typename TTo, typename TFrom>
inline constexpr bool is_optional_to_nullable_object_case_v =
    is_optional<TFrom>::value && std::is_same_v<TTo, NullableRef<object>>;

// Into a std::optional<Function<...>>, from one or from a Function: a `Callable | None` seen with another signature.
template <typename TTo, typename TFrom>
inline constexpr bool is_optional_function_case_v = false;
template <typename G, typename F>
inline constexpr bool is_optional_function_case_v<std::optional<G>, std::optional<F>> = is_function_case_v<G, F>;
template <typename G, typename F>
inline constexpr bool is_optional_function_case_v<std::optional<G>, F> = is_function_case_v<G, F>;

template <typename TTo, typename TFrom>
inline constexpr bool is_nullable_lift_case_v = is_ref<TFrom>::value && is_nullable_ref<TTo>::value;

// NullableRef<X> -> NullableRef<Y>: only reachable for X != Y (X == Y is the
// identity case, checked first) -- a nullable-to-nullable view or a
// nullable-to-nullable upcast, both realized by recursing through Ref<X> ->
// Ref<Y> (see the branch body below).
template <typename TTo, typename TFrom>
inline constexpr bool is_nullable_to_nullable_case_v = is_nullable_ref<TFrom>::value && is_nullable_ref<TTo>::value;

template <typename TTo, typename TFrom>
inline constexpr bool is_direct_construct_case_v = std::is_constructible_v<TTo, const TFrom&>;

template <typename TTo, typename TFrom>
inline constexpr bool is_object_erasure_case_v =
    !is_ref<TFrom>::value && !is_nullable_ref<TFrom>::value && !is_optional<TFrom>::value &&
    (std::is_same_v<TTo, Ref<object>> || std::is_same_v<TTo, NullableRef<object>>);

// True exactly when some non-`static_assert` branch of `natpy_variance_convert<TTo>(TFrom)`
// applies -- the query `emit_header.cpp`'s synthesized `natpy_variance_traits<G<F...>>::
// wrap<T...>` uses (per slot, via `slot_convertible_v` below) to reject a wrong-direction
// or otherwise unrealizable view request at the template level, with a readable
// `static_assert`, instead of letting a bogus view get built.
template <typename TTo, typename TFrom>
inline constexpr bool has_conversion_case_v =
    is_identity_case_v<TTo, TFrom> || is_view_case_v<TTo, TFrom> || is_tuple_case_v<TTo, TFrom> ||
    is_function_case_v<TTo, TFrom> || is_optional_function_case_v<TTo, TFrom> ||
    is_optional_to_nullable_object_case_v<TTo, TFrom> ||
    is_nullable_lift_case_v<TTo, TFrom> || is_nullable_to_nullable_case_v<TTo, TFrom> ||
    is_direct_construct_case_v<TTo, TFrom> || is_object_erasure_case_v<TTo, TFrom>;

} // namespace variance_detail

// Public query: would `natpy_variance_convert<TTo>` realize a `TFrom -> TTo`
// conversion (a same-shape pass-through counts). Used by generated code
// (emit_header.cpp's `emit_variance_view`) to constrain a synthesized
// view's `wrap<To...>` so a per-slot direction the checker never licenses
// fails to substitute, rather than compiling into an unsound view or a
// buried `static_assert` inside `natpy_variance_convert` itself.
template <typename TTo, typename TFrom>
inline constexpr bool variance_convertible = variance_detail::has_conversion_case_v<TTo, TFrom>;

template <typename TTo, typename TFrom>
TTo natpy_variance_convert(const TFrom& value) {
    using variance_detail::is_direct_construct_case_v;
    using variance_detail::is_function_case_v;
    using variance_detail::is_identity_case_v;
    using variance_detail::is_nullable_lift_case_v;
    using variance_detail::is_nullable_to_nullable_case_v;
    using variance_detail::is_object_erasure_case_v;
    using variance_detail::is_optional_function_case_v;
    using variance_detail::is_optional_to_nullable_object_case_v;
    using variance_detail::is_tuple_case_v;
    using variance_detail::is_view_case_v;
    using variance_detail::unwrap_ref;
    using variance_detail::view_conversion_trait;

    if constexpr (is_identity_case_v<TTo, TFrom>) {
        // Identity: no runtime work, a plain copy of the handle/value.
        // (A same-shape plan never reaches here in generated code --
        // checker.cpp emits no conversion at all for it -- but recursive
        // calls into element/slot positions can still land here, e.g. an
        // untouched tuple element or type argument.)
        return TTo(value);
    } else if constexpr (is_view_case_v<TTo, TFrom>) {
        // Ref<G<From...>> -> Ref<G<To...>>, same variant generic G, wrapped
        // in a synthesized G__variance_view (generic-variance.md §6).
        return view_conversion_trait<typename unwrap_ref<TFrom>::type,
                                      typename unwrap_ref<TTo>::type>::apply(value);
    } else if constexpr (is_tuple_case_v<TTo, TFrom>) {
        // Fixed tuple: convert element by element, recursively -- a nested
        // tuple, a boxed element, or an upcast element are all just another
        // `natpy_variance_convert<>` call at that slot.
        return [&]<std::size_t... I>(std::index_sequence<I...>) {
            return TTo(natpy_variance_convert<std::tuple_element_t<I, TTo>>(std::get<I>(value))...);
        }(std::make_index_sequence<std::tuple_size_v<TFrom>>{});
    } else if constexpr (is_function_case_v<TTo, TFrom>) {
        // std::function<R(A...)> -> std::function<R2(A2...)>: a Callable
        // whose parameter or return itself needs boxing, a nested view or a
        // nullable lift (generic-variance.md §6's `each(f: Callable[[T],
        // None])` case). Deliberately dispatched here, before the generic
        // `is_constructible_v` branch below: std::function's own converting
        // constructor from another std::function only ever succeeds through
        // an *implicit* per-argument/return conversion, so it would either
        // reject a shape this recursive wrapper handles soundly (e.g. an
        // int64_t parameter into a Ref<object> parameter, which needs an
        // explicit `natpy_box()`) or -- worse -- silently accept a shape it
        // resolves incorrectly by never routing element conversions through
        // `natpy_variance_convert` at all.
        return variance_detail::function_conversion_trait<TFrom, TTo>::apply(value);
    } else if constexpr (is_optional_function_case_v<TTo, TFrom>) {
        if constexpr (is_function_case_v<typename TTo::value_type, TFrom>) {
            return TTo(natpy_variance_convert<typename TTo::value_type>(value));
        } else {
            return value.has_value() ? TTo(natpy_variance_convert<typename TTo::value_type>(*value)) : TTo();
        }
    } else if constexpr (is_optional_to_nullable_object_case_v<TTo, TFrom>) {
        // std::optional<V> -> NullableRef<object>: `nullopt` is `None`,
        // never boxed; a present value is boxed on demand (never eagerly
        // for a whole container).
        if (!value.has_value()) return TTo();
        return TTo(natpy_box(*value));
    } else if constexpr (is_nullable_lift_case_v<TTo, TFrom>) {
        // Nullable lift, possibly combined with an upcast: Ref<Y> ->
        // NullableRef<X>. Routes through Ref<X> first (an upcast when
        // X != Y, identity when X == Y) so the same recursive machinery
        // realizes both at once; NullableRef<T>'s own converting
        // constructor from Ref<T> (object_{refcount,gc}.h) does the lift.
        // There is deliberately no symmetric branch for `NullableRef<T> ->
        // Ref<T>`: that narrowing has no constructor anywhere in this file,
        // so the checker licensing it by mistake is a compile error here,
        // not a runtime null check.
        return TTo(natpy_variance_convert<Ref<typename variance_detail::unwrap_nullable_ref<TTo>::type>>(value));
    } else if constexpr (is_nullable_to_nullable_case_v<TTo, TFrom>) {
        // NullableRef<X> -> NullableRef<Y>, X != Y: None stays None; a
        // present value unwraps to Ref<X>, recurses into Ref<X> -> Ref<Y>
        // (a plain upcast or a synthesized view, whichever
        // `natpy_variance_convert<Ref<Y>>` itself resolves to) and lifts the
        // result back into NullableRef<Y>. A plain-upcast X != Y pair would
        // also satisfy the generic `is_constructible_v` branch below, but a
        // view-needing pair would not, so this case is dispatched first
        // uniformly rather than splitting the two.
        if (value.is_none()) return TTo();
        return TTo(natpy_variance_convert<Ref<typename variance_detail::unwrap_nullable_ref<TTo>::type>>(
            value.unwrap()));
    } else if constexpr (is_direct_construct_case_v<TTo, TFrom>) {
        // Direct C++ construction covers every case with no boxing and no
        // view: a reference-type upcast (Ref<Derived> -> Ref<Base>,
        // NullableRef<Derived> -> NullableRef<Base>) -- already sound by
        // ordinary C++ overload resolution once the checker has restricted
        // TFrom/TTo to a licensed pair.
        return TTo(value);
    } else if constexpr (is_object_erasure_case_v<TTo, TFrom>) {
        // A plain value (a primitive, a @value_type struct, a fixed tuple)
        // erased into an `object`-typed slot: box on demand, exactly where
        // this one value is produced -- never an eager, whole-collection
        // copy (value-vs-reference.md §6).
        return TTo(natpy_box(value));
    } else {
        static_assert(!sizeof(TTo*),
                      "NatPy::rt::natpy_variance_convert: no sound conversion from TFrom to TTo -- "
                      "the checker licensed a conversion this runtime dispatcher has no case "
                      "for; this is a compiler bug, not a source-level type error.");
    }
}

// A generic class's own declared per-type-parameter variance
// (docs/03-semantics/generic-variance.md), mirroring `natpy::sema::Variance`
// (src/sema/types.h) one-for-one -- kept as a separate runtime-side enum
// (rather than reusing the compiler's own type) because this header must
// stay usable with no dependency on the compiler's sema library, only on
// the runtime headers it already includes.
enum class VarianceKind { Invariant, Covariant, Contravariant, Bivariant };

namespace variance_detail {

// Whether a single generic-class type-parameter slot can be realized by a
// synthesized view, given that slot's own declared `Kind`: a covariant slot
// (an output position) needs `From -> To`; a contravariant slot (an input
// position) needs the reverse, `To -> From` -- a caller holding the `To`-
// typed view must still be able to feed an argument down to the real
// `From`-typed method underneath (see `emit_variance_view`'s own per-
// parameter/per-return convert calls, emit_header.cpp). An invariant slot
// accepts no conversion at all, only an exact match. A Bivariant slot (a
// phantom no forwarded member's signature ever mentions, by construction --
// view_ineligibility_reason has nothing to reject, since there is no
// forwarded parameter/return to fail to convert) licenses any `From`/`To`
// pair unconditionally: no method body this trait guards ever actually
// converts a value of that slot's type, so there is nothing for this check
// to protect against.
template <VarianceKind Kind, typename From, typename To>
inline constexpr bool slot_convertible_v = Kind == VarianceKind::Covariant  ? variance_convertible<To, From>
                                            : Kind == VarianceKind::Contravariant ? variance_convertible<From, To>
                                            : Kind == VarianceKind::Bivariant ? true
                                                                                  : std::is_same_v<From, To>;

} // namespace variance_detail

// Soundness guard for a synthesized `G__variance_view`'s `wrap<To...>`
// (generic-variance.md §6/§7, emit_header.cpp's `emit_variance_view`):
// true exactly when every type-parameter slot recorded in `Slots` (a
// `constexpr` array of one `VarianceKind` per slot, in declaration order --
// e.g. `natpy_variance_traits<G<From...>>::slots`) licenses its own
// `FromTuple`/`ToTuple` element pair per `slot_convertible_v` above.
// `Slots` is taken by reference (a C++20 `auto const&` non-type template
// parameter) so the generated trait's own `static constexpr` array member
// can be named directly at the call site, with no separate array-size
// template parameter to keep in sync.
template <auto const& Slots, typename FromTuple, typename ToTuple,
          typename = std::make_index_sequence<std::tuple_size_v<FromTuple>>>
inline constexpr bool all_slots_convertible_v = false;
template <auto const& Slots, typename FromTuple, typename ToTuple, std::size_t... I>
inline constexpr bool all_slots_convertible_v<Slots, FromTuple, ToTuple, std::index_sequence<I...>> =
    (... && variance_detail::slot_convertible_v<Slots[I], std::tuple_element_t<I, FromTuple>,
                                                 std::tuple_element_t<I, ToTuple>>);

} // namespace rt
} // namespace NatPy
