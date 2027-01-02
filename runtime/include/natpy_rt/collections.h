#pragma once

#if defined(NATPY_RT_NO_GC)
#include "detail/ref_list_storage.h"
#endif
#include <initializer_list>
#include <algorithm>
#include <cmath>
#include <compare>
#include <cstdint>
#include <cstring>
#include <functional>
#include <limits>
#include <list>
#include <mutex>
#include <optional>
#include <span>
#include <tuple>
#include <type_traits>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

#include "function.h"
#include "dunder_concepts.h"
#include "exceptions.h"
#include "object.h"
#include "slicing.h"

#if !defined(NATPY_RT_NO_GC)
#include "detail/sgcl_external.h"
#include "detail/gc_set_adapter.h"
#endif

namespace NatPy {
namespace builtins {
class str;
class bytes;
template <typename T>
class list;
template <typename T>
class _Generator;
}
namespace rt {

// A bound method (`c.method`, emit_source.cpp's emit_bound_method) as a callable: the receiver, called through a
// method known at compile time, so it is one word for a `Ref` receiver and fits a std::function's inline buffer.
// `Recv` is an owning `Ref<Class>`, a `@value_type` copy, or the raw `Class*` of a callable that stays within the
// frame of the method that made it. `Method` is a member function, or a closure without captures that takes the
// receiver first (a generator method, whose raw handle it wraps).
template <auto Method, typename Recv, typename R, typename... Args>
struct BoundMethod {
    mutable Recv recv;  // a `@value_type` method is not const

    R operator()(Args... args) const {
        if constexpr (is_ref<Recv>::value) {
            return std::invoke(Method, recv.operator->(), std::forward<Args>(args)...);
        } else {
            return std::invoke(Method, recv, std::forward<Args>(args)...);
        }
    }
};

// The `Callable` of a bound method. Its identity (function.h) is the receiver object and `NameHash`, the
// natpy_type_hash of the method's name: one object has one method of a name, whichever class it is read through, and
// a hash is the same in every image of the process (shared-libraries.md I2). It stands for CPython's
// `__self__`/`__func__` pair; a `@value_type` receiver is a copy with no identity, so neither has the callable.
// A `@staticmethod`/`@classmethod` is a plain C++ function, the same callable through any receiver.
template <uint64_t NameHash, auto Method, typename Recv, typename R, typename... Args>
Function<R(Args...)> natpy_make_bound_method(Recv recv) {
    if constexpr (std::is_invocable_v<decltype(Method), Args...>) {
        return Function<R(Args...)>(Method);
    } else {
        NatpyCallableIdentity id;
        if constexpr (std::is_pointer_v<Recv> || is_ref<Recv>::value) {
            id.kind = NatpyCallableIdentity::Kind::Bound;
            const object* self;  // the same address whichever base the receiver is typed as
            if constexpr (std::is_pointer_v<Recv>) {
                self = recv;
            } else {
                self = recv.operator->();
            }
            id.a = reinterpret_cast<uintptr_t>(self);
            id.b = NameHash;
        }
        return Function<R(Args...)>::natpy_with_identity(
            std::function<R(Args...)>(BoundMethod<Method, Recv, R, Args...>{std::move(recv)}), id);
    }
}

// Unified hash dispatcher managed by the compiler.
struct PythonHasher {
    // Overload A: hashing reference-type handles. Generic dispatch (the
    // repo's standing hashing-redesign decision, not str-specific): if `T`
    // has a real, compiled `__hash__(self) -> int` method, call it (content
    // hashing, or whatever content notion the class itself defines);
    // otherwise fall back to memory-identity hashing, mirroring CPython's
    // own default (`object.__hash__` is identity-based unless a class
    // overrides it). `if constexpr` (not two overloads) since a
    // requires-clause-gated overload pair would be no more readable here --
    // matches this file's own natpy_repr/natpy_str precedent (repr.h).
    //
    // Deliberate simplification vs. real CPython: overriding `__eq__`
    // without `__hash__` does NOT implicitly make the class unhashable here
    // (CPython sets `__hash__ = None` in that case) -- each dunder is
    // dispatched independently. Documented as a known deviation in
    // AGENTS.md.
    //
    // Not noexcept: a class's own `__hash__` may raise -- notably the one a
    // non-frozen `@dataclass(eq=True)` gets (CPython's `__hash__ = None`,
    // classes-inheritance.md §5a), which raises TypeError.
    template <typename T>
    size_t operator()(const Ref<T>& obj) const {
        if constexpr (NatpyHasDunderHash<T>) {
            return static_cast<size_t>(obj->__hash__());
        } else {
            if (!obj) return static_cast<size_t>(0);
            return obj->natpy_dynamic_hash();
        }
    }

    // Overload A2: hashing nullable reference-type handles (`T | None`
    // fields/keys) -- delegates to Overload A once non-None, matching
    // CPython's own `hash(None)` for the None case (an arbitrary but fixed
    // sentinel; there is no real content to hash). Needed e.g. by a
    // `@value_type` dataclass's synthesized `__hash__` when one of its
    // fields is a nullable reference (emit_header.cpp's value_type
    // __hash__ synthesis hashes every field unconditionally).
    template <typename T>
    size_t operator()(const NullableRef<T>& obj) const {
        if (obj.is_none()) return static_cast<size_t>(0);
        return (*this)(obj.unwrap());
    }

    // `hash(None)`: the same fixed sentinel.
    size_t operator()(std::nullptr_t) const noexcept { return 0; }

    // Overload B: hashing primitives.
    size_t operator()(int64_t val) const noexcept {
        return std::hash<int64_t>()(val);
    }

    // Overload B2: a native integer (`cython.libc.stdint.uint8_t`, ...) hashes as the `int` it
    // equals, so `hash(u32(2)) == hash(2)`.
    template <typename I>
        requires std::is_integral_v<I> && (!std::is_same_v<I, bool>) && (!std::is_same_v<I, int64_t>)
    size_t operator()(I val) const noexcept {
        return std::hash<int64_t>()(static_cast<int64_t>(val));
    }

    // Overload B3: a float hashes as the `int` it equals, so `hash(2.0) == hash(2)`.
    template <typename F>
        requires std::is_floating_point_v<F>
    size_t operator()(F val) const noexcept {
        const double d = static_cast<double>(val);
        if (d >= -0x1p63 && d < 0x1p63 && d == std::trunc(d)) return (*this)(static_cast<int64_t>(d));
        return std::hash<double>()(d);
    }

    // Overload C is intentionally absent: string keys are
    // `Ref<builtins::str>` (the real stdlib-compiled class,
    // natpy_stdlib/builtins.py, wrapping a `StringStorage`), which has its
    // own `__hash__` and so routes through Overload A's generic dunder
    // dispatch above -- content hashing needs no RT-specialized overload.
    //
    // Overload D: raw std::string keys (used for **kwargs dicts where the
    // key type is std::string rather than Ref<builtins::str>).
    size_t operator()(const std::string& s) const noexcept {
        return std::hash<std::string>()(s);
    }

    // Overload E: value-category keys held directly rather than behind a
    // `Ref<T>` -- a compiled enum value (value-vs-reference.md §7), whose
    // `__hash__` is emitted alongside its defaulted `operator<=>`. Same
    // dunder dispatch as Overload A, minus the handle indirection; the
    // `static_cast<size_t>` is this call site's job, exactly as there (the
    // dunder itself always returns a Python `int`, i.e. int64_t).
    // As noexcept as the value's own `__hash__`: a non-frozen `@value_type` dataclass's raises TypeError
    // (CPython's `__hash__ = None`), and so does a frozen one's that hashes such a field.
    template <typename T>
        requires NatpyHashableValue<T>
    size_t operator()(const T& v) const noexcept(noexcept(v.__hash__())) {
        return static_cast<size_t>(v.__hash__());
    }

    // Overload F: `Optional[T]` values held by value rather than through a
    // reference handle -- mirrors PythonEquator's Overload I (see its
    // comment for the full rationale: `NullableRef<T>` is only the lowering
    // for an optional *reference* category, so a value-category optional
    // like `float | None`/`int | None` reaches here as a plain
    // `std::optional<T>` with no hasher overload otherwise). A
    // `@value_type` dataclass's synthesized `__hash__` hashes every field
    // unconditionally (emit_header.cpp), so this was a hard compile error
    // for any such struct with an `Optional[float]`/`Optional[int]` field
    // (`GridLength`-shaped) the moment it needed hashing. `None` hashes to a
    // fixed sentinel, matching Overload A2's own `NullableRef` precedent
    // just above.
    // Overload G: tuples -- CPython's xxHash-style tuple hash over the element hashes, shared
    // by fixed `std::tuple`s and `tuple[T, ...]` (natpy_hash_sequence) so equal tuples hash equal.
    static void tuple_hash_step(uint64_t& acc, uint64_t lane) noexcept {
        acc += lane * 14029467366897019727ULL;
        acc = (acc << 31) | (acc >> 33);
        acc *= 11400714785074694791ULL;
    }
    static size_t tuple_hash_finish(uint64_t acc, size_t len) noexcept {
        acc += static_cast<uint64_t>(len) ^ (2870177450012600261ULL ^ 3527539ULL);
        return acc == static_cast<uint64_t>(-1) ? static_cast<size_t>(1546275796) : static_cast<size_t>(acc);
    }
    // Not noexcept: an element can be a `Callable` (Overload H above), which can itself throw for
    // a non-plain-function, non-bound-method callable.
    template <typename... Ts>
    size_t operator()(const std::tuple<Ts...>& t) const {
        uint64_t acc = 2870177450012600261ULL;
        std::apply([&](const auto&... e) { (tuple_hash_step(acc, static_cast<uint64_t>(hash_element(e))), ...); }, t);
        return tuple_hash_finish(acc, sizeof...(Ts));
    }
    template <typename T>
    size_t hash_element(const T& v) const {
        if constexpr (std::is_integral_v<T>) return (*this)(static_cast<int64_t>(v));
        else if constexpr (requires { (*this)(v); }) return (*this)(v);
        else natpy_throw_type_error("unhashable type in a tuple");  // a value type with no `__hash__`, as in `d.items()`
    }

    // Overload H: a Callable hashes by its identity (function.h): a plain function by its address,
    // a bound method by its (receiver, method) pair -- the fields equality compares, so hash and eq
    // agree. A lambda or closure has no identity, so hashing one raises rather than returning a hash
    // that could disagree with `==`. Needed the moment a Callable is boxed to `object`
    // (`Boxed<T>::natpy_dynamic_hash` routes every boxed `T` through this dispatcher).
    template <typename R, typename... Args>
    size_t operator()(const Function<R(Args...)>& fn) const {
        if (!fn) return static_cast<size_t>(0);
        if (fn.natpy_identity().kind != NatpyCallableIdentity::Kind::None) return fn.natpy_identity().hash();
        natpy_throw_value_error(
            "callable hashing is only supported for plain functions and bound methods of class instances, not lambdas, closures or methods of a value type");
        return 0;
    }

    // Not noexcept: dispatching to a `Callable` element (Overload H above) can itself throw for a
    // non-plain-function, non-bound-method callable, and that exception must propagate rather
    // than std::terminate the program (mirrors PythonEquator's own optional overload precedent).
    template <typename T>
    size_t operator()(const std::optional<T>& opt) const {
        if (!opt.has_value()) return static_cast<size_t>(0);
        return hash_element(*opt);
    }

    // No general `@value_type` struct overload (unlike PythonEquator's
    // Overload G): a value struct is hashable only if it carries its own
    // `__hash__` (NatpyHashableValue above covers that: a compiled enum, a
    // user `__hash__`, or the one a hashable dataclass synthesizes), so there
    // is no sound generic fallback (byte-hashing a struct would disagree with
    // its field-wise `operator==`) -- an unhashable value struct as a hashed
    // key (`set[Point]`, `dict[Point, V]`) is a compile error here rather than
    // a silently wrong hash.
};

// Unified equality dispatcher managed by the compiler.
struct PythonEquator {
    // Overload A: comparing reference-type handles. Generic dispatch,
    // mirroring PythonHasher's Overload A above: if `T` has a real, compiled
    // `__eq__(self, other) -> bool` (lowered to a member `operator==`, see
    // dunder_concepts.h's NatpyHasDunderEq), call it; otherwise fall back to
    // pointer-identity comparison (CPython's `object.__eq__` default).
    template <typename T>
    bool operator()(const Ref<T>& lhs, const Ref<T>& rhs) const {
        if constexpr (NatpyHasDunderEq<T>) {
            // An element is found by identity first, whatever its `__eq__` says.
            return lhs.operator->() == rhs.operator->() || lhs == rhs;
        } else {
            if (lhs.operator->() == rhs.operator->()) return true;
            return natpy_objects_eq(lhs.operator->(), rhs.operator->());
        }
    }

    // Overload B: comparing primitives.
    bool operator()(int64_t lhs, int64_t rhs) const noexcept {
        return lhs == rhs;
    }

    // Overload C is intentionally absent: string keys are
    // `Ref<builtins::str>`, which has a real compiled `__eq__` and so routes
    // through Overload A's generic dunder dispatch above.
    //
    // Overload D: raw std::string equality (used for **kwargs dicts where the
    // key type is std::string rather than Ref<builtins::str>).
    bool operator()(const std::string& lhs, const std::string& rhs) const noexcept {
        return lhs == rhs;
    }

    // Overload E: bool/double -- needed so `list[T]`'s generic `count`/
    // `index` (natpy_stdlib/builtins.py, which use `PythonEquator` rather
    // than a bare `==` since `T` may be a reference category -- see that
    // file's own comment) compile for every `T` a `list[T]` may actually be
    // instantiated with in a real program, not just the container-key
    // types (`Ref<T>`/`int64_t`/`std::string`). A class template's virtual
    // methods are all implicitly instantiated together (needed to build the
    // vtable) even for a `T`
    // the program never actually calls `.count()`/`.index()` against, so
    // missing overloads here surface as a hard compile error the first
    // time any `list[bool]`/`list[double]` exists anywhere in the program.
    bool operator()(bool lhs, bool rhs) const noexcept { return lhs == rhs; }
    bool operator()(double lhs, double rhs) const noexcept { return lhs == rhs; }
    // A native scalar (`list[cython.libc.stdint.uint8_t]`, `list[cython.float]`), compared in its own type.
    template <typename N>
        requires std::is_arithmetic_v<N> && (!std::is_same_v<N, bool>) && (!std::is_same_v<N, int64_t>) &&
                 (!std::is_same_v<N, double>)
    bool operator()(N lhs, N rhs) const noexcept {
        return lhs == rhs;
    }

    // Overload G: `@value_type` dataclass structs held by value (a
    // `list[Point]` is a flat array of `Point`s -- value-vs-reference.md §5,
    // and see NatpyValueStruct on why every `list<T>` instantiation forces
    // this dispatcher for its own `T`). A frozen dataclass compiles to a
    // struct with a member `operator==` comparing field by field
    // (classes-inheritance.md's dataclass equality), which *is* the Python
    // `==` semantics for it, so compare through that directly instead of
    // this struct's reference-category identity fallback. Constrained on the
    // comparison being available; a value struct with no `__eq__` (no
    // `operator==` emitted) takes Overload G2 instead.
    // This also covers a compiled enum value (value-vs-reference.md §7,
    // `operator<=> = default` gives it `==` too) -- deliberately the ONLY
    // by-value equality overload in this struct (PythonHasher, just above,
    // keeps its own narrower NatpyHashableValue-gated overload for hashing,
    // since not every value struct has a compiled `__hash__`): a second,
    // NatpyHashableValue-gated overload here would be ambiguous against this
    // one for any T satisfying both, since C++20 constraint subsumption
    // cannot relate two differently-spelled concept expressions even when
    // one logically implies the other.
    template <typename T>
        requires NatpyValueStruct<T> && std::equality_comparable<T>
    bool operator()(const T& lhs, const T& rhs) const {
        return lhs == rhs;
    }

    // Overload G2: a value struct with no `__eq__`. Python compares such an object by identity, and
    // a copied value has none, so no two are equal: `in`/`count()`/`index()` on a `list[P]` find
    // nothing, as CPython finds no distinct object equal (value-vs-reference.md §5). A direct `==`
    // between two of them is a compile error instead (checker.cpp).
    template <typename T>
        requires NatpyValueStruct<T> && (!std::equality_comparable<T>)
    bool operator()(const T&, const T&) const {
        return false;
    }

    // Overload H: `Callable[...]` values, which lower to `std::function`.
    // `std::function` has no `operator==` at all, and a class template's
    // virtual methods are instantiated wholesale to build its vtable -- so
    // without this overload, merely declaring a `list[Callable[[int], int]]`
    // anywhere is a hard compile error out of `list<T>::remove`/`index`/
    // `count`, none of which the program need ever call.
    //
    // Python compares callables by identity (function.h): a plain function by address, a bound
    // method by its (receiver, method) pair, matching CPython's `instancemethod.__eq__`. When either
    // side has an identity the answer is known (a plain function never equals a bound method); two
    // lambdas or closures have none, so comparing them raises rather than answering `False` for what
    // may be the same callable.
    template <typename R, typename... Args>
    bool operator()(const Function<R(Args...)>& lhs, const Function<R(Args...)>& rhs) const {
        return natpy_same_callable(lhs, rhs);
    }
    template <typename R, typename... Args, typename Q, typename... Brgs>
        requires(!std::is_same_v<R(Args...), Q(Brgs...)>)
    bool operator()(const Function<R(Args...)>& lhs, const Function<Q(Brgs...)>& rhs) const {
        return natpy_same_callable(lhs, rhs);
    }
    template <typename F, typename G>
    static bool natpy_same_callable(const F& lhs, const G& rhs) {
        if (!lhs || !rhs) return !lhs && !rhs;
        const NatpyCallableIdentity& l = lhs.natpy_identity();
        const NatpyCallableIdentity& r = rhs.natpy_identity();
        if (l.kind != NatpyCallableIdentity::Kind::None || r.kind != NatpyCallableIdentity::Kind::None) return l == r;
        natpy_throw_value_error(
            "callable equality is only supported for plain functions and bound methods of class instances, not lambdas, closures or methods of a value type");
        return false;
    }

    // Two functions named directly (`C.f == C.g` of static or class methods): by address.
    template <typename R, typename... Args, typename Q, typename... Brgs>
    bool operator()(R (*lhs)(Args...), Q (*rhs)(Brgs...)) const noexcept {
        return natpy_function_identity(lhs) == natpy_function_identity(rhs);
    }

    // The same comparison when only one side is already a `Function`:
    // a bare `def`-function argument (`fns.remove(twice)`) reaches codegen
    // as a raw function pointer, so it is wrapped before dispatching to the
    // overload above. The two-`Function` overload is more specialized
    // and still wins when both sides are already wrapped.
    template <typename R, typename... Args, typename U>
        requires(!natpy_is_function_v<U>) && std::is_constructible_v<Function<R(Args...)>, const U&>
    bool operator()(const Function<R(Args...)>& lhs, const U& rhs) const {
        return (*this)(lhs, Function<R(Args...)>(rhs));
    }

    template <typename R, typename... Args, typename U>
        requires(!natpy_is_function_v<U>) && std::is_constructible_v<Function<R(Args...)>, const U&>
    bool operator()(const U& lhs, const Function<R(Args...)>& rhs) const {
        return (*this)(Function<R(Args...)>(lhs), rhs);
    }

    // Overload E: nullable reference handles -- None compares equal only to
    // None; two non-None handles recurse through the overloads above.
    template <typename T>
    bool operator()(const NullableRef<T>& lhs, const NullableRef<T>& rhs) const {
        if (lhs.is_none()) return rhs.is_none() || natpy_equals_none(rhs.unwrap());
        if (rhs.is_none()) return natpy_equals_none(lhs.unwrap());
        return (*this)(lhs.unwrap(), rhs.unwrap());
    }

    // Overload I: `Optional[T]` values held by value rather than through a
    // reference handle -- `NullableRef<T>` (Overload E, just above) is
    // type_mapping.cpp's lowering for an optional *reference* category
    // (`Optional[SomeRefClass]`); a value-category optional (`Optional[int]`,
    // and critically `Optional[Callable[...]]`, whose `V` in a
    // `dict[K, Optional[Callable[...]]]`/`list[Optional[Callable[...]]]`
    // lowers `std::function` wrapped in a plain `std::optional`, not
    // `NullableRef`) has no overload here at all otherwise. Missing this was
    // a real regression: `dict[K, V].__eq__`/`set[T].__eq__` (both call
    // through `PythonEquator` for their own `K`/`V`/`T`) are ordinary
    // methods of a polymorphic, GC-tracked class template, and (like every
    // virtual method of such a class -- see Overload D/H's own comments on
    // this) get instantiated for a concrete `dict<K, V>`/`set<T>` the moment
    // any instance of it is constructed at all, never mind whether the
    // program ever actually calls `==` on that instance. Without this
    // overload, merely holding a `dict[SomeRefClass, Optional[Callable]]`
    // field anywhere is a hard compile error, even though nothing ever
    // compares it. Not `noexcept`: dispatching to Overload H below can
    // itself throw for a non-plain-function callable, and that exception
    // must propagate rather than `std::terminate` the program.
    template <typename T>
    bool operator()(const std::optional<T>& lhs, const std::optional<T>& rhs) const {
        if (!lhs.has_value() || !rhs.has_value()) return !lhs.has_value() && !rhs.has_value();
        return (*this)(*lhs, *rhs);
    }

    // Overload F: tuples (e.g. `list[tuple[int, str]]`, `dict[K, V].items()`
    // -> `list[tuple[K, V]]`) -- element-wise, dispatching each element back
    // through `(*this)` (i.e. through this same PythonEquator) rather than
    // relying on `std::tuple`'s own built-in `operator==`. This matters for
    // a `Ref<T>` element: `Ref<T>` itself has no `operator==` of its own
    // (only a handful of specific reference types -- any `T` satisfying
    // `NatpyHasDunderEq` via Overload A's concept-gated dispatch -- are
    // comparable at all), so
    // `std::tuple<Ref<T>, ...>`'s generated `operator==` fails to compile
    // outright for a plain reference-type element with no `__eq__`
    // override (this can surface via `dict[SomeClass, V]`'s `items()`
    // forcing `list<tuple<K, V>>` to fully instantiate, since `dict<K, V>`
    // is polymorphic and every virtual method's return type must be
    // complete -- collections.md §6). Routing through `(*this)` reuses this
    // struct's own per-category dispatch (identity fallback included) for
    // every element instead.
    template <typename Tuple, size_t... Is>
    bool tuple_equal_impl(const Tuple& lhs, const Tuple& rhs, std::index_sequence<Is...>) const {
        return (... && (*this)(std::get<Is>(lhs), std::get<Is>(rhs)));
    }

    template <typename... Ts>
    bool operator()(const std::tuple<Ts...>& lhs, const std::tuple<Ts...>& rhs) const {
        return tuple_equal_impl(lhs, rhs, std::index_sequence_for<Ts...>{});
    }
};

// Integer comparison by value whatever the two types' signedness, as Python compares ints
// (primitives.md §2.6): C++20's std::cmp_* family, with `char` (whose signedness is the platform's)
// promoted to `int` first, since std::cmp_* does not take it.
template <typename I>
constexpr auto natpy_cmp_operand(I v) noexcept {
    if constexpr (std::is_same_v<I, char> || std::is_same_v<I, bool>) return static_cast<int>(v);
    else return v;
}
template <typename A, typename B>
inline constexpr bool natpy_both_integral_v = std::is_integral_v<A> && std::is_integral_v<B> &&
                                              !std::is_same_v<A, bool> && !std::is_same_v<B, bool>;
template <typename A, typename B>
constexpr bool natpy_int_eq(A a, B b) noexcept { return std::cmp_equal(natpy_cmp_operand(a), natpy_cmp_operand(b)); }
template <typename A, typename B>
constexpr bool natpy_int_ne(A a, B b) noexcept { return !natpy_int_eq(a, b); }
template <typename A, typename B>
constexpr bool natpy_int_lt(A a, B b) noexcept { return std::cmp_less(natpy_cmp_operand(a), natpy_cmp_operand(b)); }
template <typename A, typename B>
constexpr bool natpy_int_le(A a, B b) noexcept { return !natpy_int_lt(b, a); }
template <typename A, typename B>
constexpr bool natpy_int_gt(A a, B b) noexcept { return natpy_int_lt(b, a); }
template <typename A, typename B>
constexpr bool natpy_int_ge(A a, B b) noexcept { return !natpy_int_lt(a, b); }

// How an integer stands to a float, by value: a double holds every integer only up to 2**53. Compare with 0, which a
// NaN answers as Python does.
template <typename I>
constexpr std::partial_ordering natpy_int_float_order(I i, double d) noexcept {
    const double rounded = static_cast<double>(i);
    // Rounding never carries `i` past `d`; it can only land on it.
    if (rounded != d) [[likely]] return rounded <=> d;
    if constexpr (sizeof(I) < sizeof(int64_t)) {
        return std::partial_ordering::equivalent;
    } else {
        constexpr double past = 2.0 * static_cast<double>(std::numeric_limits<I>::max() / 2 + 1);  // 2**63 or 2**64
        if (d == past) return std::partial_ordering::less;
        return i <=> static_cast<I>(d);
    }
}
// The order of any two numbers, by value.
template <typename A, typename B>
constexpr std::partial_ordering natpy_number_order(A a, B b) noexcept {
    if constexpr (std::is_floating_point_v<A> && std::is_floating_point_v<B>) {
        return static_cast<double>(a) <=> static_cast<double>(b);
    } else if constexpr (std::is_floating_point_v<B>) {
        return natpy_int_float_order(a, static_cast<double>(b));
    } else if constexpr (std::is_floating_point_v<A>) {
        return 0 <=> natpy_int_float_order(b, static_cast<double>(a));
    } else {
        return natpy_int_lt(a, b)   ? std::partial_ordering::less
               : natpy_int_eq(a, b) ? std::partial_ordering::equivalent
                                    : std::partial_ordering::greater;
    }
}

// Boxed<T>'s dynamic `==`/`hash()`: by value, numbers across int/float/bool as in CPython.
template <typename T>
bool natpy_equals_boxed_number(T v, object* o) {
    if (auto* i = natpy_try_cast<Boxed<int64_t>>(o)) return natpy_number_order(v, i->value) == 0;
    if (auto* d = natpy_try_cast<Boxed<double>>(o)) return natpy_number_order(v, d->value) == 0;
    if (auto* b = natpy_try_cast<Boxed<bool>>(o)) return natpy_number_order(v, b->value) == 0;
    return false;
}

inline bool natpy_is_boxed_number(object* o) {
    return natpy_try_cast<Boxed<int64_t>>(o) != nullptr || natpy_try_cast<Boxed<double>>(o) != nullptr ||
           natpy_try_cast<Boxed<bool>>(o) != nullptr;
}

inline std::string natpy_type_name(object* p);
[[noreturn]] inline void natpy_throw_unordered(const char* op, object* lhs, object* rhs) {
    natpy_throw_type_error(std::string("'") + op + "' not supported between instances of '" + natpy_type_name(lhs) + "' and '" + natpy_type_name(rhs) + "'");
}

// `lhs OP rhs` by the comparison dunders of the objects' own classes. Apart from natpy_dynamic_order, in the runtime's owner, so
// that the numbers and strings it is mostly asked about stay inline.
NATPY_RT_API bool natpy_order_by_class(object* lhs, object* rhs, const char* op);  // detail/state_impl.h

// `lhs OP rhs` of two objects whose static classes define no such ordering (dunder_concepts.h).
inline bool natpy_dynamic_order(object* lhs, object* rhs, const char* op) {
    if (auto* a = natpy_try_cast<Boxed<int64_t>>(lhs)) {
        if (auto* b = natpy_try_cast<Boxed<int64_t>>(rhs)) {
            if (op[0] == '<') return op[1] == '=' ? a->value <= b->value : a->value < b->value;
            return op[1] == '=' ? a->value >= b->value : a->value > b->value;
        }
    }
    std::partial_ordering order = std::partial_ordering::unordered;
    const auto with_number = [](object* o, auto&& use) {
        if (auto* i = natpy_try_cast<Boxed<int64_t>>(o)) use(i->value);
        else if (auto* d = natpy_try_cast<Boxed<double>>(o)) use(d->value);
        else use(natpy_try_cast<Boxed<bool>>(o)->value);
    };
    const auto is_str = [](object* o) { return o->__class__()->__name__ == "str"; };
    if (natpy_is_boxed_number(lhs) && natpy_is_boxed_number(rhs)) {
        with_number(lhs, [&](auto a) { with_number(rhs, [&](auto b) { order = natpy_number_order(a, b); }); });
    } else if (lhs != nullptr && rhs != nullptr && is_str(lhs) && is_str(rhs)) {
        order = lhs->natpy_dynamic_str_utf8() <=> rhs->natpy_dynamic_str_utf8();
    } else {
        return natpy_order_by_class(lhs, rhs, op);
    }
    const bool equal = op[1] == '=' && order == 0;
    return equal || (op[0] == '<' ? order < 0 : order > 0);
}

// `==` between two tuples held as objects in different shapes (a boxed fixed tuple, a
// `tuple[T, ...]` of any element type): item by item, each by its own dynamic `==`.
inline bool natpy_tuple_objects_eq(object* a, object* b) {
    detail::NatpyTupleCollect x;
    detail::NatpyTupleCollect y;
    if (a == nullptr || b == nullptr || !a->natpy_tuple_visit(x) || !b->natpy_tuple_visit(y)) return false;
    if (x.items.size() != y.items.size()) return false;
    for (size_t i = 0; i < x.items.size(); ++i) {
        const NullableRef<object>& p = x.items[i];
        const NullableRef<object>& q = y.items[i];
        if (p.is_none() || q.is_none()) {
            if (p.is_none() != q.is_none()) return false;
            continue;
        }
        Ref<object> lhs(p.unwrap());
        Ref<object> rhs(q.unwrap());
        if (!natpy_objects_eq(lhs.operator->(), rhs.operator->())) return false;
    }
    return true;
}

// `==` between two containers whose classes differ in their type arguments (a `list[Animal]` and a `list[Dog]`), two
// mappings or two sets: item by item, a fixed tuple by its own items.
struct NatpySequenceItem {
    NullableRef<object> value;
    std::vector<NatpySequenceItem> tuple;
    bool is_tuple = false;
};
struct NatpySequenceCollect final : NatpyItemSink {
    std::vector<NatpySequenceItem> items;
    void natpy_put(int64_t v) override { items.push_back({natpy_box(v), {}}); }
    void natpy_put(double v) override { items.push_back({natpy_box(v), {}}); }
    void natpy_put(bool v) override { items.push_back({natpy_box(v), {}}); }
    void natpy_put(const NullableRef<object>& v) override {
        detail::NatpyTupleCollect parts;
        if (v.is_none() || !v.get()->natpy_tuple_visit(parts)) {
            items.push_back({v, {}});
            return;
        }
        NatpySequenceCollect inner;
        for (const NullableRef<object>& part : parts.items) inner.natpy_put(part);
        items.push_back({NullableRef<object>(), std::move(inner.items), true});
    }
    void natpy_put_tuple(void (*feed)(NatpyItemSink& sink, const void* tuple), const void* tuple) override {
        NatpySequenceCollect inner;
        feed(inner, tuple);
        items.push_back({NullableRef<object>(), std::move(inner.items), true});
    }
    static bool same(const std::vector<NatpySequenceItem>& a, const std::vector<NatpySequenceItem>& b) {
        return std::equal(a.begin(), a.end(), b.begin(), b.end(), [](const NatpySequenceItem& x, const NatpySequenceItem& y) {
            return x.is_tuple == y.is_tuple && natpy_objects_eq(x.value.get(), y.value.get()) && same(x.tuple, y.tuple);
        });
    }
    static size_t hash(const NatpySequenceItem& item) {
        if (!item.is_tuple) return PythonHasher{}(item.value);
        return item.tuple.empty() ? 0 : hash(item.tuple[0]);  // a value in `d.items()` may have no hash
    }
    // Whether both hold the same entries of `width` items (a key, or a key and its value) in any order.
    static bool same_entries(const std::vector<NatpySequenceItem>& a, const std::vector<NatpySequenceItem>& b, size_t width) {
        if (a.size() != b.size()) return false;
        std::unordered_multimap<size_t, size_t> at;
        for (size_t i = 0; i < b.size(); i += width) at.emplace(hash(b[i]), i);
        for (size_t i = 0; i < a.size(); i += width) {
            const auto [first, last] = at.equal_range(hash(a[i]));
            const auto entry = [&](const std::vector<NatpySequenceItem>& from, size_t k, size_t n) {
                return std::vector<NatpySequenceItem>(from.begin() + static_cast<std::ptrdiff_t>(k),
                                                      from.begin() + static_cast<std::ptrdiff_t>(k + n));
            };
            const auto found = std::find_if(first, last, [&](const auto& e) { return same(entry(a, i, 1), entry(b, e.second, 1)); });
            if (found == last || !same(entry(a, i, width), entry(b, found->second, width))) return false;
        }
        return true;
    }
};
// 0 or 1, -1 for objects that are no such pair.
inline int natpy_container_objects_eq(object* a, object* b) {
    const bool one_class = a->__natpy_ti__()->origin == b->__natpy_ti__()->origin;
    NatpySequenceCollect x;
    NatpySequenceCollect y;
    const NatpyItems left = a->natpy_dynamic_items(x);
    if (left == NatpyItems::Sequence && !one_class) return -1;
    const NatpyItems right = b->natpy_dynamic_items(y);
    const auto is_mapping = [](NatpyItems k) {
        return k == NatpyItems::Mapping || k == NatpyItems::OrderedMapping || k == NatpyItems::OtherMapping;
    };
    if (is_mapping(left) && is_mapping(right)) {
        // A mapping of the user's own may have an `__eq__` to ask.
        if (right == NatpyItems::OtherMapping && left != right) return -1;
        if (left != NatpyItems::OrderedMapping || right != left) return NatpySequenceCollect::same_entries(x.items, y.items, 2);
    } else if (left != right) {
        return -1;
    } else if (left == NatpyItems::Set) {
        return NatpySequenceCollect::same_entries(x.items, y.items, 1);
    }
    return NatpySequenceCollect::same(x.items, y.items);
}

// `==` of the value `v` of a box: 0 or 1, -1 for an operand that is no value of its kind.
template <typename T>
int natpy_boxed_eq(const T& v, object* other) {
    if constexpr (natpy_is_std_tuple_v<T>) {
        if (auto* same = natpy_try_cast<Boxed<T>>(other)) return PythonEquator{}(v, same->value);
        if (other == nullptr || !other->natpy_is_tuple()) return -1;
        Ref<object> self = natpy_box(v);
        return natpy_tuple_objects_eq(self.operator->(), other);
    } else if constexpr (std::is_arithmetic_v<T>) {
        if (auto* same = natpy_try_cast<Boxed<T>>(other)) return v == same->value;
        return natpy_is_boxed_number(other) ? natpy_equals_boxed_number(v, other) : -1;
    } else if constexpr (requires { PythonEquator{}(v, v); }) {
        auto* same = natpy_try_cast<Boxed<T>>(other);
        return same != nullptr ? PythonEquator{}(v, same->value) : -1;
    } else {
        return -1;
    }
}

template <typename T>
size_t natpy_boxed_hash(const T& v) {
    if constexpr (requires { PythonHasher{}(v); }) {
        return PythonHasher{}(v);
    } else {
        return std::hash<const void*>()(static_cast<const void*>(&v));
    }
}

// Every compiled reference class's dynamic `==`/`hash()` override (emit_header.cpp).
// The class a compiled `__eq__` takes as `other` (a base of `T` when the dunder is declared on
// an ancestor, so siblings of `T` compare through it), else `T`.
template <typename C, typename R, typename A>
A natpy_eq_param_of(R (C::*)(A));
template <typename C, typename R, typename A>
A natpy_eq_param_of(R (C::*)(A) const);
template <typename X>
struct natpy_ref_pointee {
    using type = void;
};
template <typename X>
struct natpy_ref_pointee<Ref<X>> {
    using type = X;
};
template <typename X>
struct natpy_ref_pointee<NullableRef<X>> {
    using type = X;
};
template <typename T>
struct natpy_dunder_eq_target {
    using type = T;
};
template <typename T>
    requires requires { &T::operator==; }
struct natpy_dunder_eq_target<T> {
    using declared = typename natpy_ref_pointee<std::remove_cvref_t<decltype(natpy_eq_param_of(&T::operator==))>>::type;
    using type = std::conditional_t<std::is_void_v<declared>, T, declared>;
};

// `self == other` by the class's own `__eq__`: 0 or 1, -1 when it declares none, or one that takes no such operand.
template <typename T>
int natpy_eq_answer(T* self, object* other) {
    if constexpr (NatpyHasDunderEq<T>) {
        if constexpr (NatpyEqTakesNone<T>) {
            if (other == nullptr) return self->operator==(nullptr);
        }
        if (other == nullptr) return -1;
        if (auto* o = natpy_try_cast<typename natpy_dunder_eq_target<T>::type>(other)) return natpy_call_eq(*self, natpy_self_ref(o));
        if (self->natpy_is_tuple() && other->natpy_is_tuple()) return natpy_tuple_objects_eq(self, other);
        if constexpr (ti_detail::dyn_entries<T>::has_items) return natpy_container_objects_eq(self, other);
        return -1;
    } else if constexpr (ti_detail::dyn_entries<T>::has_items) {
        return other != nullptr ? natpy_container_objects_eq(self, other) : -1;  // a mapping of the user's own
    } else {
        return self->NatPy::rt::object::natpy_default_eq(other) ? 1 : -1;
    }
}
template <typename T>
bool natpy_dynamic_eq_of(T* self, object* other) {
    return natpy_eq_answer(self, other) > 0;
}

template <typename T>
size_t natpy_dynamic_hash_of(T* self) {
    if constexpr (NatpyHasDunderHash<T>) {
        return static_cast<size_t>(self->__hash__());
    } else {
        return self->NatPy::rt::object::natpy_default_hash();
    }
}

// `hash()` of a `tuple[T, ...]`: the same algorithm as PythonHasher's fixed-tuple overload.
template <typename It>
int64_t natpy_hash_sequence(It first, It last) {
    PythonHasher h;
    uint64_t acc = 2870177450012600261ULL;
    size_t n = 0;
    for (; first != last; ++first, ++n) PythonHasher::tuple_hash_step(acc, static_cast<uint64_t>(h.hash_element(*first)));
    return static_cast<int64_t>(PythonHasher::tuple_hash_finish(acc, n));
}

// ---- Cross-type equality and membership (operators-dunders.md §5b) ----------
// `x in c`, `seq.index(x)`/`count(x)` take any value, as CPython's
// `__contains__(self, key: object)` does: a candidate matches exactly when Python `==`
// says so. A C++ conversion that could change the value is never taken instead
// (`1.5 in set[int]` must not look up `1`).

template <typename T> struct natpy_nullable_elem {};
template <typename U> struct natpy_nullable_elem<NullableRef<U>> { using type = U; };

template <typename T> inline constexpr bool natpy_is_optional_v = false;
template <typename U> inline constexpr bool natpy_is_optional_v<std::optional<U>> = true;

// A `T | None` of either representation.
template <typename T>
inline constexpr bool natpy_can_be_none_v = natpy_is_optional_v<T> || is_nullable_ref<T>::value;

// A handle-shaped operand (`Ref`, `NullableRef`, a bare `this`): the only kind whose
// runtime class can carry an `__eq__` accepting some other class's instances.
template <typename T>
inline constexpr bool natpy_is_handle_v = is_ref<T>::value || is_nullable_ref<T>::value || std::is_pointer_v<T>;

// Whether `==` of two `T` runs none of the user's code, so that nothing changes under a loop that compares them in place.
template <typename T>
inline constexpr bool natpy_pure_eq_v = !natpy_is_handle_v<T> && !requires { T::natpy_eq_runs_code; };
template <>
inline constexpr bool natpy_pure_eq_v<Ref<NatPy::builtins::str>> = true;
template <>
inline constexpr bool natpy_pure_eq_v<NullableRef<NatPy::builtins::str>> = true;
template <>
inline constexpr bool natpy_pure_eq_v<Ref<NatPy::builtins::bytes>> = true;
template <typename U>
inline constexpr bool natpy_pure_eq_v<Ref<NatPy::builtins::list<U>>> = natpy_pure_eq_v<U>;
template <typename U>
inline constexpr bool natpy_pure_eq_v<std::optional<U>> = natpy_pure_eq_v<U>;
template <typename... Ts>
inline constexpr bool natpy_pure_eq_v<std::tuple<Ts...>> = (natpy_pure_eq_v<Ts> && ...);
// The same of `<`, which a struct has only from its class.
template <typename T>
inline constexpr bool natpy_pure_order_v = std::is_arithmetic_v<T>;
template <>
inline constexpr bool natpy_pure_order_v<Ref<NatPy::builtins::str>> = true;

// A `cython.pointer`, which is no handle to an object.
template <typename T>
inline constexpr bool natpy_is_native_pointer_v = std::is_pointer_v<T> && !std::is_convertible_v<T, const object*>;

// `a is b` of two values of a type parameter, either of which may be None: one object, or for a type whose values have no
// identity, one a copy of the other. Runs no user code: the analyses take `is` for a comparison of two pointers. A struct is
// compared with its `==` unless codegen gave it natpy_same_fields.
template <typename A, typename B>
bool natpy_same_object(const A& a, const B& b) {
    if constexpr (natpy_is_optional_v<A> && natpy_is_optional_v<B>) {
        return a.has_value() && b.has_value() ? natpy_same_object(*a, *b) : a.has_value() == b.has_value();
    } else if constexpr (natpy_is_optional_v<A>) {
        return a.has_value() && natpy_same_object(*a, b);
    } else if constexpr (natpy_is_optional_v<B>) {
        return b.has_value() && natpy_same_object(a, *b);
    } else if constexpr (natpy_is_native_pointer_v<A> && natpy_is_native_pointer_v<B>) {
        return a == b;
    } else if constexpr (natpy_is_handle_v<A> && natpy_is_handle_v<B>) {
        const auto pointer = [](const auto& x) -> object* {
            if constexpr (std::is_pointer_v<std::decay_t<decltype(x)>>) return x;
            else return x.get();
        };
        return natpy_view_target_or_null(pointer(a)) == natpy_view_target_or_null(pointer(b));
    } else if constexpr (variance_detail::is_std_tuple<A>::value && variance_detail::is_std_tuple<B>::value) {
        if constexpr (std::tuple_size_v<A> != std::tuple_size_v<B>) {
            return false;
        } else {
            return [&]<size_t... I>(std::index_sequence<I...>) {
                return (natpy_same_object(std::get<I>(a), std::get<I>(b)) && ...);
            }(std::make_index_sequence<std::tuple_size_v<A>>{});
        }
    } else if constexpr (natpy_is_function_v<A> || natpy_is_function_v<B>) {
        return PythonEquator{}(a, b);
    } else if constexpr (!std::is_same_v<A, B>) {
        // Two widths of native integer hold the same Python `int`; an `int` is no `float` nor `bool`, whatever it equals.
        if constexpr (natpy_both_integral_v<A, B>) return natpy_int_eq(a, b);
        else return false;
    } else if constexpr (requires { a.natpy_same_fields(b, [](const auto&, const auto&) { return true; }); }) {
        return a.natpy_same_fields(b, [](const auto& x, const auto& y) { return natpy_same_object(x, y); });
    } else if constexpr (std::is_empty_v<A>) {
        return true;
    } else {
        // A NaN is itself, and so is a struct of plain memory that holds one.
        if constexpr (std::is_trivially_copyable_v<A>) {
            if (std::memcmp(&a, &b, sizeof(A)) == 0) return true;
        }
        if constexpr (std::is_floating_point_v<A>) return false;  // 0.0 is no copy of -0.0
        else if constexpr (std::equality_comparable<A> && natpy_pure_eq_v<A>) return a == b;
        else return std::addressof(a) == std::addressof(b);
    }
}

// `x` as an `object` handle: a reference upcast, a value boxed, `None` null.
template <typename X>
NullableRef<object> natpy_as_object(const X& x) {
    if constexpr (is_ref<X>::value || is_nullable_ref<X>::value) {
        return natpy_to_object(x);
    } else if constexpr (std::is_pointer_v<X>) {
        if (x == nullptr) return NullableRef<object>();
        return NullableRef<object>(Ref<object>(natpy_self_ref(x)));
    } else if constexpr (natpy_is_optional_v<X>) {
        if (!x.has_value()) return NullableRef<object>();
        return natpy_as_object(*x);
    } else if constexpr (natpy_is_none_value_v<X>) {
        return NullableRef<object>();
    } else {
        return NullableRef<object>(natpy_box(x));
    }
}

// `x is True` / `x is False` of an `object`.
inline bool natpy_is_bool(const NullableRef<object>& x, bool value) noexcept {
    const auto* const b = natpy_try_cast<Boxed<bool>>(x.get());
    return b != nullptr && b->value == value;
}

// `x is member` of an `object` and an enum member. An `IntEnum`/`StrEnum` member is the `int` or `str` it equals. Runs no
// user code.
template <typename T>
bool natpy_is_member(const NullableRef<object>& x, const T& member) {
    if constexpr (is_ref<T>::value) {
        auto* const held = natpy_try_cast<typename T::element_type>(x.get());
        return held != nullptr && PythonEquator{}(natpy_borrow_to_owned(held), member);
    } else {
        const auto* const held = natpy_try_cast<Boxed<T>>(x.get());
        return held != nullptr && held->value == member;
    }
}

// CPython's `type(x).__name__` for an error message.
inline std::string natpy_type_name(object* p) {
    if (p == nullptr) return "NoneType";
    if (natpy_try_cast<Boxed<int64_t>>(p) != nullptr) return "int";
    if (natpy_try_cast<Boxed<double>>(p) != nullptr) return "float";
    if (natpy_try_cast<Boxed<bool>>(p) != nullptr) return "bool";
    return std::string(p->__class__()->__name__);
}
inline std::string natpy_type_name(const NullableRef<object>& x) { return natpy_type_name(x.get()); }

// CPython's TypeError for `<` (or `>`...) with a None operand.
template <typename A, typename B>
[[noreturn]] void natpy_throw_none_order(const A& a, const B& b, const char* op = "<") {
    natpy_throw_type_error(std::string("'") + op + "' not supported between instances of '" +
                           natpy_type_name(natpy_as_object(a)) + "' and '" + natpy_type_name(natpy_as_object(b)) + "'");
}

// The number `x` is as a `K` (int/float/bool), or nullopt when no `K` equals it
// (`1.5` as an int, `2` as a bool, `456` as a `uint8_t`).
template <typename K, typename X>
std::optional<K> natpy_numeric_key(X x) {
    if constexpr (std::is_same_v<K, bool>) {
        if (x == static_cast<X>(0)) return false;
        if (x == static_cast<X>(1)) return true;
        return std::nullopt;
    } else if constexpr (std::is_integral_v<K> && std::is_floating_point_v<X>) {
        double d = static_cast<double>(x);
        if (!std::isfinite(d) || d != std::trunc(d) || d < -9223372036854775808.0 || d >= 9223372036854775808.0) {
            return std::nullopt;
        }
        // Then as an integer into K, so `300.0` is no `uint8_t` key.
        return natpy_numeric_key<K>(static_cast<int64_t>(d));
    } else if constexpr (std::is_integral_v<K> && std::is_integral_v<X>) {
        K k = static_cast<K>(x);
        if (!natpy_int_eq(k, x)) return std::nullopt;
        return k;
    } else if constexpr (std::is_integral_v<X>) {
        const K k = static_cast<K>(x);
        if (natpy_int_float_order(x, k) != 0) return std::nullopt;
        return k;
    } else {
        return static_cast<K>(x);
    }
}

// The `K` an `object` holds at runtime, if it is one (a `K` instance, or a boxed value
// numerically equal to one).
template <typename K>
std::optional<K> natpy_key_from_object(const NullableRef<object>& o) {
    if constexpr (natpy_is_optional_v<K>) {
        if (o.is_none()) return K(std::nullopt);
        if (std::optional<typename K::value_type> v = natpy_key_from_object<typename K::value_type>(o)) return K(*v);
        return std::nullopt;
    } else if constexpr (is_nullable_ref<K>::value) {
        if (o.is_none()) return K();
        using C = typename natpy_nullable_elem<K>::type;
        C* p = natpy_try_cast<C>(o.operator->());
        if (p == nullptr) return std::nullopt;
        return K(natpy_self_ref<C>(p));
    } else {
        if (o.is_none()) return std::nullopt;
        object* p = o.operator->();
        if constexpr (is_ref<K>::value) {
            using C = typename K::element_type;
            C* c = natpy_try_cast<C>(p);
            if (c == nullptr) return std::nullopt;
            return natpy_self_ref<C>(c);
        } else if constexpr (std::is_arithmetic_v<K>) {
            if (auto* i = natpy_try_cast<Boxed<int64_t>>(p)) return natpy_numeric_key<K>(i->value);
            if (auto* d = natpy_try_cast<Boxed<double>>(p)) return natpy_numeric_key<K>(d->value);
            if (auto* b = natpy_try_cast<Boxed<bool>>(p)) return natpy_numeric_key<K>(b->value);
            return std::nullopt;
        } else {
            if (auto* b = natpy_try_cast<Boxed<K>>(p)) return b->value;
            return std::nullopt;
        }
    }
}

// True for a handle to a `tuple[T, ...]` (`builtins._VarTuple<T>`), the class a fixed-shape tuple converts to.
template <typename H>
inline constexpr bool natpy_is_var_tuple_handle_v =
    natpy_is_handle_v<H> && requires { H::element_type::natpy_from_fixed(std::tuple<>{}); };

// A raw object pointer, whose key natpy_lookup_key finds by its runtime class and not by an implicit conversion. A
// function pointer is a value like any other: a bare `def f(): ...` name converts to a `Callable` key.
template <typename X>
inline constexpr bool natpy_is_data_pointer_v = std::is_pointer_v<X> && !std::is_function_v<std::remove_pointer_t<X>>;

// The `K`-typed key a lookup for `x` must use: `x` itself when it already is a `K` or
// widens to one without changing its value (an upcast, `int` into `int | None`), else
// whatever `K` it holds at runtime -- nullopt when it holds none, in which case only a
// cross-type `__eq__` could still match (natpy_is_handle_v).
template <typename K, typename X>
std::optional<K> natpy_lookup_key(const X& x) {
    if constexpr (std::is_same_v<X, K>) {
        return x;
    } else if constexpr (std::is_arithmetic_v<K> && std::is_arithmetic_v<X>) {
        return natpy_numeric_key<K>(x);
    } else if constexpr (natpy_is_optional_v<K> && !natpy_is_handle_v<X>) {
        if constexpr (natpy_is_optional_v<X>) {
            if (!x.has_value()) return K(std::nullopt);
            return natpy_lookup_key<K>(*x);
        } else if constexpr (natpy_is_none_value_v<X>) {
            return K(std::nullopt);
        } else {
            if (std::optional<typename K::value_type> v = natpy_lookup_key<typename K::value_type>(x)) return K(*v);
            return std::nullopt;
        }
    } else if constexpr (natpy_is_std_tuple_v<K> && natpy_is_std_tuple_v<X>) {
        // A tuple key converts element by element, each by value (`(257, 2)` is no
        // `tuple[uint8_t, int]` key).
        if constexpr (std::tuple_size_v<K> != std::tuple_size_v<X>) {
            return std::nullopt;
        } else {
            return [&]<size_t... I>(std::index_sequence<I...>) -> std::optional<K> {
                std::tuple<std::optional<std::tuple_element_t<I, K>>...> parts{
                    natpy_lookup_key<std::tuple_element_t<I, K>>(std::get<I>(x))...};
                if (!(std::get<I>(parts).has_value() && ...)) return std::nullopt;
                return K(*std::get<I>(parts)...);
            }(std::make_index_sequence<std::tuple_size_v<K>>{});
        }
    } else if constexpr (natpy_is_var_tuple_handle_v<K> && natpy_is_std_tuple_v<X>) {
        using E = std::decay_t<decltype(*std::declval<const K&>()->begin())>;
        return std::apply([](const auto&... e) -> std::optional<K> {
            auto parts = std::make_tuple(natpy_lookup_key<E>(e)...);
            return std::apply([](const auto&... p) -> std::optional<K> {
                if (!(p.has_value() && ...)) return std::nullopt;
                return K(K::element_type::natpy_from_fixed(std::tie(*p...)));
            }, parts);
        }, x);
    } else if constexpr (natpy_is_std_tuple_v<K> && natpy_is_var_tuple_handle_v<X>) {
        if constexpr (is_nullable_ref<X>::value) {
            if (x.is_none()) return std::nullopt;
        }
        if (x->len() != std::tuple_size_v<K>) return std::nullopt;
        return [&]<size_t... I>(std::index_sequence<I...>) -> std::optional<K> {
            [[maybe_unused]] auto items = x->begin();
            std::tuple<std::optional<std::tuple_element_t<I, K>>...> parts{
                natpy_lookup_key<std::tuple_element_t<I, K>>(items[I])...};
            if (!(std::get<I>(parts).has_value() && ...)) return std::nullopt;
            return K(*std::get<I>(parts)...);
        }(std::make_index_sequence<std::tuple_size_v<K>>{});
    } else if constexpr (!std::is_arithmetic_v<X> && !natpy_is_data_pointer_v<X> && std::is_convertible_v<const X&, K>) {
        return K(x);
    } else {
        return natpy_key_from_object<K>(natpy_as_object(x));
    }
}

template <typename T>
inline constexpr bool natpy_is_std_function_v = false;
template <typename R, typename... Args>
inline constexpr bool natpy_is_std_function_v<std::function<R(Args...)>> = true;
template <typename R, typename... Args>
inline constexpr bool natpy_is_std_function_v<Function<R(Args...)>> = true;

// Python `a == b` for operands of any two static types. Two different handles compare
// through their runtime classes' own `__eq__`, reflected when the left one's does not
// accept the right (CPython's NotImplemented fallback).
template <typename A, typename B>
bool natpy_py_eq(const A& a, const B& b) {
    if constexpr (std::is_same_v<A, B>) {
        return PythonEquator{}(a, b);
    } else if constexpr (std::is_arithmetic_v<A> && std::is_arithmetic_v<B>) {
        return natpy_number_order(a, b) == 0;
    } else if constexpr ((natpy_is_std_function_v<A> || natpy_is_std_function_v<B>) &&
                         requires { PythonEquator{}(a, b); }) {
        return PythonEquator{}(a, b);
    } else if constexpr (std::is_arithmetic_v<A> && natpy_is_handle_v<B>) {
        return natpy_py_eq(b, a);
    } else {
        if constexpr (std::is_arithmetic_v<B> && natpy_is_handle_v<A>) {
            object* const held = a.get();
            if (natpy_equals_boxed_number(b, held)) return true;
            if (held == nullptr || natpy_is_boxed_number(held)) return false;
        }
        NullableRef<object> oa = natpy_as_object(a);
        NullableRef<object> ob = natpy_as_object(b);
        object* pa = oa.operator->();
        object* pb = ob.operator->();
        // None equals only what an `__eq__` that takes it says.
        if (pa == nullptr) return pb == nullptr || pb->natpy_dynamic_eq(nullptr);
        if (pb == nullptr) return pa->natpy_dynamic_eq(nullptr);
        return natpy_objects_eq(pa, pb);
    }
}

// Python's ordered-container comparison, by value (primitives.md §2.6): the first unequal pair of
// elements decides with its own `<` -- integers of any signedness by value, nested tuples
// recursively -- and equal prefixes compare by length. -1 (less), 0 (equal), 1 (greater) or 2
// (unordered: a NaN pair, where every ordering is False).
template <typename A, typename B>
int natpy_value_compare(const A& a, const B& b);
template <typename A, typename B>
int natpy_seq_compare(const A& a, const B& b);
template <typename A, typename B>
bool natpy_seq_equal(const A& a, const B& b);
template <typename A, typename B>
bool natpy_dict_equal(const A& a, const B& b);

// What a handle's class is as a container, by its own C++ surface: two instantiations of one compare by value.
template <typename T>
concept NatpyDictHandle = natpy_is_handle_v<T> && requires(const T& t) {
    t->contains_key(t->begin()->first);
    t->getitem(t->begin()->first);
};
template <typename T>
concept NatpyListHandle = natpy_is_handle_v<T> && requires(const T& t) {
    t->append(*t->begin());
    t->getitem(int64_t{0});
};
template <typename A, typename B>
inline constexpr bool natpy_seq_pair_v =
    !std::is_same_v<A, B> && ((NatpyListHandle<A> && NatpyListHandle<B>) ||
                              (natpy_is_var_tuple_handle_v<A> && natpy_is_var_tuple_handle_v<B>));

template <size_t I = 0, typename... A, typename... B>
int natpy_tuple_compare(const std::tuple<A...>& a, const std::tuple<B...>& b) {
    if constexpr (I == sizeof...(A) || I == sizeof...(B)) {
        return int{sizeof...(A) > sizeof...(B)} - int{sizeof...(A) < sizeof...(B)};
    } else {
        int c = natpy_value_compare(std::get<I>(a), std::get<I>(b));
        if (c != 0) return c;
        return natpy_tuple_compare<I + 1>(a, b);
    }
}

template <typename A, typename B>
int natpy_value_compare(const A& a, const B& b) {
    if constexpr (natpy_is_std_tuple_v<A> && natpy_is_std_tuple_v<B>) {
        return natpy_tuple_compare(a, b);
    } else if constexpr (std::is_arithmetic_v<A> && std::is_arithmetic_v<B>) {
        const std::partial_ordering order = natpy_number_order(a, b);
        return order < 0 ? -1 : order == 0 ? 0 : order > 0 ? 1 : 2;
    } else if constexpr (natpy_seq_pair_v<A, B>) {
        if (a.operator->() == nullptr || b.operator->() == nullptr) {
            return a.operator->() == nullptr && b.operator->() == nullptr ? 0 : 2;
        }
        return natpy_seq_compare(a, b);
    } else if constexpr (!std::is_same_v<A, B> && natpy_is_handle_v<A> && natpy_is_handle_v<B> &&
                         std::is_convertible_v<const A&, B>) {
        return natpy_value_compare(static_cast<B>(a), b);
    } else if constexpr (!std::is_same_v<A, B> && natpy_is_handle_v<A> && natpy_is_handle_v<B> &&
                         std::is_convertible_v<const B&, A>) {
        return natpy_value_compare(a, static_cast<A>(b));
    } else {
        if (natpy_py_eq(a, b)) return 0;
        if constexpr (natpy_can_be_none_v<A> || natpy_can_be_none_v<B>) {
            if (natpy_is_none(a) || natpy_is_none(b)) natpy_throw_none_order(a, b);
            return natpy_value_compare(natpy_unwrap(a), natpy_unwrap(b));
        } else if constexpr (requires { a < b; b < a; }) {
            if (a < b) return -1;
            if (b < a) return 1;
        }
        return 2;
    }
}

// Equality alone never instantiates `<`, so `==` works on elements that have no ordering
// (`str | None`).
template <typename A, typename B>
bool natpy_value_equal(const A& a, const B& b) {
    if constexpr (natpy_is_std_tuple_v<A> && natpy_is_std_tuple_v<B>) {
        if constexpr (std::tuple_size_v<A> != std::tuple_size_v<B>) {
            return false;
        } else {
            return [&]<size_t... I>(std::index_sequence<I...>) {
                return (natpy_value_equal(std::get<I>(a), std::get<I>(b)) && ...);
            }(std::make_index_sequence<std::tuple_size_v<A>>{});
        }
    } else if constexpr (natpy_both_integral_v<A, B>) {
        return natpy_int_eq(a, b);
    } else if constexpr ((natpy_is_optional_v<A> || natpy_is_optional_v<B>) && !natpy_is_handle_v<A> &&
                         !natpy_is_handle_v<B>) {
        auto held = [](const auto& x) {
            if constexpr (natpy_is_optional_v<std::decay_t<decltype(x)>>) return x;
            else return std::optional(x);
        };
        const auto x = held(a);
        const auto y = held(b);
        if (!x.has_value() || !y.has_value()) return x.has_value() == y.has_value();
        return natpy_value_equal(*x, *y);
    } else if constexpr (natpy_seq_pair_v<A, B> ||
                         (!std::is_same_v<A, B> && NatpyDictHandle<A> && NatpyDictHandle<B>)) {
        if (a.operator->() == nullptr || b.operator->() == nullptr) {
            return a.operator->() == nullptr && b.operator->() == nullptr;
        }
        if constexpr (natpy_seq_pair_v<A, B>) return natpy_seq_equal(a, b);
        else return natpy_dict_equal(a, b);
    } else {
        return natpy_py_eq(a, b);
    }
}

// What a `list[bool]` hands out of its packed bits.
template <typename X>
inline constexpr bool natpy_is_bit_proxy_v =
    std::is_same_v<X, std::vector<bool>::reference> || std::is_same_v<X, std::vector<bool>::const_reference>;

// An element as its own type.
template <typename X>
decltype(auto) natpy_element_value(const X& x) {
    if constexpr (natpy_is_bit_proxy_v<X>) {
        return static_cast<bool>(x);
    } else {
        return (x);
    }
}

// Runs `decide(x, y)` over the items two sequences pair up until it gives something, which it returns, else 0; `pure` says
// that it runs none of the user's code, which might change either one.
template <bool Pure, typename A, typename B, typename F>
int natpy_first_decided(const A& a, const B& b, F&& decide) {
    if constexpr (Pure) {
        auto ai = a->begin();
        auto bi = b->begin();
        for (; ai != a->end() && bi != b->end(); ++ai, ++bi) {
            if (int c = decide(natpy_element_value(*ai), natpy_element_value(*bi)); c != 0) return c;
        }
    } else {
        const auto x = a;  // held, as the items are
        const auto y = b;
        for (size_t i = 0; i < x->len() && i < y->len(); ++i) {
            const auto p = natpy_element_value(*(x->begin() + static_cast<int64_t>(i)));
            const auto q = natpy_element_value(*(y->begin() + static_cast<int64_t>(i)));
            if (int c = decide(p, q); c != 0) return c;
        }
    }
    return 0;
}
template <typename S>
using natpy_item_t = std::decay_t<decltype(natpy_element_value(*std::declval<const S&>()->begin()))>;

template <typename A, typename B>
inline constexpr bool natpy_pure_order_items_v = natpy_pure_order_v<natpy_item_t<A>> && natpy_pure_order_v<natpy_item_t<B>>;
template <typename A, typename B>
inline constexpr bool natpy_pure_eq_items_v = natpy_pure_eq_v<natpy_item_t<A>> && natpy_pure_eq_v<natpy_item_t<B>>;

// Two sequences (`list[uint8_t]` against `list[int]`) compared as natpy_value_compare does.
template <typename A, typename B>
int natpy_seq_compare(const A& a, const B& b) {
    const int c = natpy_first_decided<natpy_pure_order_items_v<A, B>>(
        a, b, [](const auto& x, const auto& y) { return natpy_value_compare(x, y); });
    if (c != 0) return c;
    return a->len() == b->len() ? 0 : a->len() < b->len() ? -1 : 1;
}

template <typename A, typename B>
bool natpy_seq_equal(const A& a, const B& b) {
    if (a->len() != b->len()) return false;
    if constexpr (std::is_arithmetic_v<natpy_item_t<A>> && std::is_same_v<natpy_item_t<A>, natpy_item_t<B>>) {
        return std::equal(a->begin(), a->end(), b->begin());
    }
    const int c = natpy_first_decided<natpy_pure_eq_items_v<A, B>>(a, b, [](const auto& x, const auto& y) {
        if constexpr (std::is_same_v<decltype(x), decltype(y)>) return PythonEquator{}(x, y) ? 0 : 1;
        else return natpy_value_equal(x, y) ? 0 : 1;
    });
    return c == 0 && a->len() == b->len();
}

// Two sets of different element types: equal when they hold the same values.
template <typename A, typename B>
bool natpy_set_equal(const A& a, const B& b) {
    if (a->len() != b->len()) return false;
    for (auto&& x : *a) {
        if (!b->natpy_contains(x)) return false;
    }
    return true;
}

// `a <= b` (Subset) or `a >= b`, proper when Strict, between sets of different element types.
template <bool Subset, bool Strict, typename A, typename B>
bool natpy_set_order(const A& a, const B& b) {
    if constexpr (!Subset) {
        return natpy_set_order<true, Strict>(b, a);
    } else {
        if (a->len() > b->len()) return false;
        if constexpr (Strict) {
            if (a->len() == b->len()) return false;
        }
        for (auto&& x : *a) {
            if (!b->natpy_contains(x)) return false;
        }
        return true;
    }
}

// An `OrderedDict`'s mapping is its `_data`; a `dict` is its own.
template <typename D>
decltype(auto) natpy_dict_of(const D& d) {
    if constexpr (requires { d->_data; }) return (d->_data);
    else return (d);
}

// Two dicts of different key or value types: the same keys, each with an equal value.
template <typename X, typename Y>
bool natpy_dict_equal(const X& x, const Y& y) {
    const auto& a = natpy_dict_of(x);
    const auto& b = natpy_dict_of(y);
    using KeyB = std::decay_t<decltype(b->begin()->first)>;
    if (a->len() != b->len()) return false;
    for (const auto& entry : *a) {
        const std::optional<KeyB> key = natpy_lookup_key<KeyB>(entry.first);
        if (!key.has_value() || !b->contains_key(*key)) return false;
        if (!natpy_value_equal(entry.second, b->getitem(*key))) return false;
    }
    return true;
}

// Two `OrderedDict`s: their keys in the same order as well.
template <typename A, typename B>
bool natpy_ordered_dict_equal(const A& a, const B& b) {
    return natpy_seq_equal(a->_keys, b->_keys) && natpy_dict_equal(a, b);
}

// Python `hash(v)`, consistent with an `object` holding `v`.
template <typename T>
size_t natpy_py_hash(const T& v) {
    if constexpr (natpy_is_handle_v<T>) {
        NullableRef<object> o = natpy_as_object(v);
        return o.is_none() ? static_cast<size_t>(0) : o->natpy_dynamic_hash();
    } else {
        return natpy_boxed_hash(v);
    }
}

// Python `x == e` against elements `e` of type `T`, the strategy decided once per
// search: an exact-type operand compares directly; any other is first reduced to the
// `T` it holds at runtime; failing that, only two handles can still compare equal
// (through a cross-type `__eq__`) -- a value never equals a handle holding no such
// value.
template <typename T, typename X>
struct NatpyEqMatcher {
    const X& x;
    std::optional<T> key;

    // A fixed-shape tuple against `tuple[E, ...]` elements compares in place: no key is built.
    static constexpr bool kFixedAgainstVarTuple = natpy_is_var_tuple_handle_v<T> && natpy_is_std_tuple_v<X>;
    // None against elements that are none, one of which may say that it equals it.
    static constexpr bool kNoneAgainstHandle = [] {
        if constexpr (is_ref<T>::value) return natpy_is_none_value_v<X> && natpy_may_equal_none_v<typename natpy_ref_pointee<T>::type>;
        else return false;
    }();
    // The types alone say that some element may equal `x`.
    static constexpr bool kAlwaysPossible = std::is_same_v<X, T> || kFixedAgainstVarTuple || kNoneAgainstHandle ||
                                            (natpy_is_handle_v<T> && natpy_is_handle_v<X>) ||
                                            (natpy_is_none_value_v<T> && natpy_is_none_value_v<X>);

    bool possible() const {
        if constexpr (kAlwaysPossible) {
            return true;
        } else if constexpr (natpy_is_none_value_v<T>) {
            return natpy_is_none(x);
        } else {
            return key.has_value();
        }
    }

    bool operator()(const T& e) const {
        if constexpr (std::is_same_v<X, T>) {
            return PythonEquator{}(e, x);
        } else if constexpr (kNoneAgainstHandle) {
            return natpy_equals_none(e);
        } else if constexpr (kFixedAgainstVarTuple) {
            if constexpr (is_nullable_ref<T>::value) {
                if (e.is_none()) return false;
            }
            return e->natpy_equals_fixed(x);
        } else if constexpr (natpy_is_none_value_v<T>) {
            return true;  // each is None, and so is what is possible
        } else {
            if (key.has_value()) return PythonEquator{}(e, *key);
            if constexpr (natpy_is_handle_v<T> && natpy_is_handle_v<X>) return natpy_py_eq(e, x);
            else return false;
        }
    }
};

template <typename T, typename X>
NatpyEqMatcher<T, X> natpy_eq_matcher(const X& x) {
    if constexpr (std::is_same_v<X, T> || NatpyEqMatcher<T, X>::kFixedAgainstVarTuple) {
        return NatpyEqMatcher<T, X>{x, std::nullopt};
    } else {
        return NatpyEqMatcher<T, X>{x, natpy_lookup_key<T>(x)};
    }
}

// A fixed-shape tuple searched among `T` handles that are no `tuple[E, ...]` (`Sequence[int]`, `object`) is boxed
// once, before the search, and compared as the object it is.
template <typename T, typename X>
inline constexpr bool natpy_search_boxes_tuple_v =
    natpy_is_std_tuple_v<X> && natpy_is_handle_v<T> && !natpy_is_var_tuple_handle_v<T>;

// A sequence read while the user's code may change it: `seq` itself, held, and its items as copies. The loops that call
// nothing of the user's walk the storage instead.
template <typename P>
auto natpy_held_sequence(const P& seq) {
    return seq;  // a handle, or `this`, which the caller of the method holds
}
template <typename P>
auto natpy_item_at(const P& seq, int64_t i) {
    return natpy_element_value(*(seq->begin() + i));
}

int natpy_unheld_eq(object* item, object* other);  // type_info.h

// Calls `found(i)` for each index i in [start, stop) whose element of `seq` equals `x`, until it returns true.
template <typename T, typename P, typename X, typename F>
void natpy_scan(const P& seq, const X& x, int64_t start, int64_t stop, F&& found) {
    if constexpr (natpy_search_boxes_tuple_v<T, X>) {
        natpy_scan<T>(seq, natpy_as_object(x), start, stop, found);
    } else if constexpr (natpy_pure_eq_v<T> && natpy_pure_eq_v<X>) {
        const NatpyEqMatcher<T, X> match = natpy_eq_matcher<T>(x);
        if (!match.possible()) return;
        const int64_t n = std::min(stop, static_cast<int64_t>(seq->len()));
        auto it = seq->begin() + std::min(start, n);
        for (int64_t i = start; i < n; ++i, ++it) {
            if (match(*it) && found(i)) return;
        }
    } else {
        const auto held = natpy_held_sequence(seq);
        const X wanted = x;
        const NatpyEqMatcher<T, X> match = natpy_eq_matcher<T>(wanted);
        if (!match.possible()) return;
        for (int64_t i = start; i < std::min(stop, static_cast<int64_t>(held->len())); ++i) {
            // Holding an item costs more than a comparison that runs none of the user's code.
            if constexpr ((is_ref<T>::value || is_nullable_ref<T>::value) && (std::is_same_v<X, T> || natpy_is_none_value_v<X>)) {
                object* const at = (*(held->begin() + i)).get();
                int known;
                if constexpr (natpy_is_none_value_v<X>) known = natpy_unheld_eq(at, nullptr);
                else if constexpr (NatpyHasDunderEq<typename natpy_ref_pointee<T>::type>) known = at == wanted.get() ? 1 : -1;
                else known = natpy_unheld_eq(at, wanted.get());
                if (known == 1 && found(i)) return;
                if (known >= 0) continue;
            }
            const T item = natpy_item_at(held, i);
            if (match(item) && found(i)) return;
        }
    }
}

// The index in [start, stop) of the first element of `seq` equal to `x`, or -1.
template <typename T, typename P, typename X>
int64_t natpy_scan_index(const P& seq, const X& x, int64_t start = 0, int64_t stop = std::numeric_limits<int64_t>::max()) {
    int64_t at = -1;
    natpy_scan<T>(seq, x, start, stop, [&at](int64_t i) {
        at = i;
        return true;
    });
    return at;
}

// How many elements of `seq` equal `x`.
template <typename T, typename P, typename X>
int64_t natpy_scan_count(const P& seq, const X& x) {
    int64_t n = 0;
    natpy_scan<T>(seq, x, 0, std::numeric_limits<int64_t>::max(), [&n](int64_t) {
        ++n;
        return false;
    });
    return n;
}

// A `list[bool]` read by index as `bool`s: `std::vector<bool>` gives a proxy, which no template takes for one.
template <typename It>
struct NatpyBitCursor {
    It at;
    bool operator[](int64_t i) const { return at[i]; }
};
template <typename It>
NatpyBitCursor<It> natpy_bit_cursor(It at) {
    return {at};
}

// `x in seq` over anything with `begin()`/`end()` reached through `->` (a `Ref` or a
// bare `this`); `seq` is evaluated once.
template <typename P, typename X>
bool natpy_seq_contains(const P& seq, const X& x) {
    using R = std::decay_t<decltype(*seq->begin())>;
    using T = std::conditional_t<natpy_is_bit_proxy_v<R>, bool, R>;
    return natpy_scan_index<T>(seq, x) >= 0;
}

// `x in r` for a `range` (or anything with an int `contains`): a non-integral value is
// never a member.
template <typename C, typename X>
bool natpy_int_container_contains(C c, const X& x) {
    std::optional<int64_t> key = natpy_lookup_key<int64_t>(x);
    return key.has_value() && c.contains(*key);
}

// The hashed-container fallback once no `K` key could be derived from `x`: CPython's
// own rule, a key with `x`'s hash that compares `==` to it (reachable only between two
// handles, see NatpyEqMatcher).
template <typename K, typename It, typename X, typename Proj>
bool natpy_hashed_cross_contains(It first, It last, const X& x, Proj proj) {
    if constexpr (natpy_search_boxes_tuple_v<K, X>) {
        return natpy_hashed_cross_contains<K>(first, last, natpy_as_object(x), proj);
    } else if constexpr (natpy_is_handle_v<K> && natpy_is_handle_v<X>) {
        NullableRef<object> ox = natpy_as_object(x);
        if (ox.is_none()) return false;
        size_t hx = ox->natpy_dynamic_hash();
        for (; first != last; ++first) {
            const K& k = proj(*first);
            if (natpy_py_hash(k) == hx && natpy_py_eq(k, x)) return true;
        }
    }
    return false;
}

template <typename K, typename It, typename X>
bool natpy_hashed_cross_contains(It first, It last, const X& x) {
    return natpy_hashed_cross_contains<K>(first, last, x, [](const K& k) -> const K& { return k; });
}

// `d.update(other)`'s pairs: `other` is a mapping when it has `keys()` (CPython's own
// test), else an iterable of `(key, value)` tuples; each key/value converts to the
// target's own K/V exactly as a typed slot would (an upcast, or boxing into `object`).
template <typename K, typename V, typename M, typename F>
void natpy_for_each_update_pair(const M& other, F&& put) {
    if constexpr (is_nullable_ref<M>::value) {
        if (!other.is_none()) natpy_for_each_update_pair<K, V>(other.unwrap(), put);
    } else if constexpr (natpy_is_optional_v<M>) {
        if (other.has_value()) natpy_for_each_update_pair<K, V>(*other, put);
    } else if constexpr (natpy_is_none_value_v<M>) {
        return;
    } else if constexpr (requires { other->keys(); }) {
        auto keys = other->keys()->__iter__();
        while (keys->__next__()) {
            auto k = keys->__value__();
            put(natpy_variance_convert<K>(k), natpy_variance_convert<V>(other->__getitem__(k)));
        }
    } else if constexpr (requires { other->begin(); other->end(); }) {
        for (const auto& pair : *other) {
            put(natpy_variance_convert<K>(std::get<0>(pair)), natpy_variance_convert<V>(std::get<1>(pair)));
        }
    } else if constexpr (requires { other->__iter__(); }) {
        auto it = other->__iter__();
        while (it->__next__()) {
            auto pair = it->__value__();
            put(natpy_variance_convert<K>(std::get<0>(pair)), natpy_variance_convert<V>(std::get<1>(pair)));
        }
    } else {
        natpy_throw_type_error("'" + natpy_type_name(natpy_as_object(other)) + "' object is not iterable");
    }
}

// What `f.cache_info()` and `f.cache_clear()` reach of `f`'s store: one per cached function, which finds its store here
// once the function has first been called.
class LruCacheHandle {
public:
    struct Store {
        virtual ~Store() = default;
        virtual void clear() = 0;
        virtual void counts(int64_t& hits, int64_t& misses, int64_t& size) = 0;
    };
    explicit LruCacheHandle(int64_t maxsize) : maxsize(maxsize) {}

    void clear() {
        if (Store* s = store.load(std::memory_order_acquire)) s->clear();
    }
    // `functools._CacheInfo`, named by the caller so that the runtime never spells the stdlib type.
    template <typename Info>
    Info info() {
        int64_t hits = 0, misses = 0, size = 0;
        if (Store* s = store.load(std::memory_order_acquire)) s->counts(hits, misses, size);
        return Info(hits, misses, maxsize < 0 ? std::nullopt : std::optional<int64_t>(maxsize), size);
    }

    const int64_t maxsize;
    std::atomic<Store*> store{nullptr};
};

// `functools.lru_cache`'s store: the argument tuple keys the cached result, and once
// `maxsize` entries are held the least recently used one goes first (`maxsize < 0`: unbounded, 0: nothing is kept).
// Each cached function owns one for the life of the program; a lookup and an insertion each take the lock, the
// function body itself runs outside it (it may call the cached function again).
template <typename K, typename V>
class LruCache final : public LruCacheHandle::Store {
public:
    explicit LruCache(LruCacheHandle& handle) : maxsize_(handle.maxsize) {
        handle.store.store(this, std::memory_order_release);
    }

    // The cached result for `key`, made the most recently used, if there is one: a copy, since another thread may drop
    // the entry.
    std::optional<V> find(const K& key) {
        std::lock_guard<std::mutex> hold(lock_);
        auto it = index_.find(key);
        if (it == index_.end()) {
            ++misses_;
            return std::nullopt;
        }
        ++hits_;
        entries_.splice(entries_.begin(), entries_, it->second);
        return it->second->second;
    }

    // The entries die outside the lock: a `__del__` may call the cached function.
    void clear() override {
        std::list<std::pair<K, V>> dropped;
        decltype(index_) dropped_index;
        std::lock_guard<std::mutex> hold(lock_);
        dropped.swap(entries_);
        dropped_index.swap(index_);
        hits_ = misses_ = 0;
    }

    void counts(int64_t& hits, int64_t& misses, int64_t& size) override {
        std::lock_guard<std::mutex> hold(lock_);
        hits = hits_;
        misses = misses_;
        size = static_cast<int64_t>(entries_.size());
    }

    void put(K key, V value) {
        if (maxsize_ == 0) return;
        std::lock_guard<std::mutex> hold(lock_);
        auto it = index_.find(key);
        if (it != index_.end()) {
            it->second->second = std::move(value);
            entries_.splice(entries_.begin(), entries_, it->second);
            return;
        }
        entries_.emplace_front(std::move(key), std::move(value));
        index_.emplace(entries_.front().first, entries_.begin());
        if (maxsize_ > 0 && static_cast<int64_t>(entries_.size()) > maxsize_) {
            index_.erase(entries_.back().first);
            entries_.pop_back();
        }
    }

private:
    int64_t maxsize_;
    int64_t hits_ = 0;
    int64_t misses_ = 0;
    std::mutex lock_;
    std::list<std::pair<K, V>> entries_;
    std::unordered_map<K, typename std::list<std::pair<K, V>>::iterator, PythonHasher, PythonEquator> index_;
};

// Unified less-than dispatcher managed by the compiler.  Mirrors
// PythonEquator's dispatch pattern: if T defines `__lt__`, call it;
// otherwise fall back to identity (pointer) comparison for reference types
// and native `<` for primitives.
template <typename T>
bool natpy_less(const T& a, const T& b);

struct PythonLess {
    // Overload A: reference-type handles.
    template <typename T>
    bool operator()(const Ref<T>& lhs, const Ref<T>& rhs) const {
        return lhs < rhs;
    }

    // Overload B: primitives.
    bool operator()(int64_t lhs, int64_t rhs) const noexcept {
        return lhs < rhs;
    }

    // Overload C is intentionally absent: string keys are
    // `Ref<builtins::str>`, which has a real compiled `__lt__` and so routes
    // through Overload A's generic dunder dispatch above.
    //
    // Overload D: raw std::string ordering (used for **kwargs).
    bool operator()(const std::string& lhs, const std::string& rhs) const noexcept {
        return lhs < rhs;
    }

    // Overload E: bool/double.
    bool operator()(bool lhs, bool rhs) const noexcept { return !lhs && rhs; }
    bool operator()(double lhs, double rhs) const noexcept { return lhs < rhs; }
    // A native scalar (`sorted(list[uint8_t])`), ordered in its own type.
    template <typename N>
        requires std::is_arithmetic_v<N> && (!std::is_same_v<N, bool>) && (!std::is_same_v<N, int64_t>) &&
                 (!std::is_same_v<N, double>)
    bool operator()(N lhs, N rhs) const noexcept {
        return lhs < rhs;
    }

    // Overload F: nullable handles and values: None has no order.
    template <typename T>
    bool operator()(const NullableRef<T>& lhs, const NullableRef<T>& rhs) const {
        if (lhs.is_none() || rhs.is_none()) natpy_throw_none_order(lhs, rhs);
        return (*this)(lhs.unwrap_unchecked(), rhs.unwrap_unchecked());
    }
    template <typename T>
        requires requires(const PythonLess& less, const T& a, const T& b) { less(a, b); }
    bool operator()(const std::optional<T>& lhs, const std::optional<T>& rhs) const {
        if (!lhs.has_value() || !rhs.has_value()) natpy_throw_none_order(lhs, rhs);
        return (*this)(*lhs, *rhs);
    }

    // Overload H: `@value_type` structs held by value -- their own `operator<` (a user
    // `__lt__`, or the one `@dataclass(order=True)` synthesizes), like PythonEquator's
    // Overload G.
    template <typename T>
        requires NatpyValueStruct<T> && requires(const T& a, const T& b) { a < b; }
    bool operator()(const T& lhs, const T& rhs) const {
        return lhs < rhs;
    }

    // Overload G: tuples -- the first pair of unequal elements decides.
    template <size_t I = 0, typename Tuple>
    bool tuple_less(const Tuple& lhs, const Tuple& rhs) const {
        if constexpr (I == std::tuple_size_v<Tuple>) {
            return false;
        } else {
            if (PythonEquator{}(std::get<I>(lhs), std::get<I>(rhs))) return tuple_less<I + 1>(lhs, rhs);
            return natpy_less(std::get<I>(lhs), std::get<I>(rhs));
        }
    }

    // Constrained like the `std::optional` overload, so NatpyPythonOrderable sees through a tuple to its elements: one
    // that starts with an ordered element raises only when it comes to one that is not, as `sorted(d.items())` need not.
    template <typename T, typename... Ts>
        requires requires(const PythonLess& less, const T& a, const T& b) { less(a, b); }
    bool operator()(const std::tuple<T, Ts...>& lhs, const std::tuple<T, Ts...>& rhs) const {
        return tuple_less(lhs, rhs);
    }
};

// Whether PythonLess orders two `T`s. False for a `@value_type` with no `<` (no `__lt__`, no `order=True`) and for
// a tuple or `std::optional` holding one -- the element types whose sort CPython rejects with TypeError. The checker
// rejects such a sort where it can see it (no key, or a key whose result is such a type); this concept keeps the
// shape it cannot see -- a `key` that is None only at run time -- compiling (natpy_throw_unorderable).
template <typename T>
concept NatpyPythonOrderable = requires(const PythonLess& less, const T& a, const T& b) {
    { less(a, b) } -> std::convertible_to<bool>;
};

// The Python name of `T` for an ordering error: a `@value_type`'s own class name, else natpy_value_type_name.
template <typename T>
std::string natpy_order_type_name() {
    if constexpr (requires { T::s__class__()->__name__; }) {
        return std::string(T::s__class__()->__name__);
    } else {
        return natpy_value_type_name<T>();
    }
}

// CPython's TypeError for a sort that has to compare two `T`s with no `<`. A sort of fewer than two elements
// compares nothing and does not raise, in CPython as here.
template <typename T>
[[noreturn]] void natpy_throw_unorderable() {
    const std::string name = natpy_order_type_name<T>();
    natpy_throw_type_error("'<' not supported between instances of '" + name + "' and '" + name + "'");
}

// `a < b` for `min`/`max`, by the rule a sort orders by.
template <typename T>
bool natpy_less(const T& a, const T& b) {
    if constexpr (NatpyPythonOrderable<T>) return PythonLess{}(a, b);
    else natpy_throw_unorderable<T>();
}

// `@dataclass`-synthesized `__eq__`/`__hash__`/ordering (classes-inheritance.md §5a) over the
// fields with `compare=True`, CPython 3.13+'s shape: `==` field by field, `hash()` of the field
// tuple, and ordering as tuple comparison (the first field that is not `==` decides). A field type
// the dispatchers cannot compare/hash/order raises TypeError at comparison time, as CPython would,
// instead of failing to compile the class that merely declares such a field.
template <typename T>
bool natpy_dataclass_field_eq(const T& a, const T& b) {
    if constexpr (requires { PythonEquator{}(a, b); }) {
        return PythonEquator{}(a, b);
    } else {
        natpy_throw_type_error("dataclass field does not support '=='");
    }
}

template <typename T>
size_t natpy_dataclass_field_hash(const T& v) {
    if constexpr (requires { PythonHasher{}(v); }) {
        return PythonHasher{}(v);
    } else {
        natpy_throw_type_error("unhashable dataclass field");
    }
}

template <typename... Ts>
int64_t natpy_dataclass_hash(const Ts&... fields) {
    uint64_t acc = 2870177450012600261ULL;
    (PythonHasher::tuple_hash_step(acc, static_cast<uint64_t>(natpy_dataclass_field_hash(fields))), ...);
    return static_cast<int64_t>(PythonHasher::tuple_hash_finish(acc, sizeof...(Ts)));
}

// The four comparisons `@dataclass(order=True)` synthesizes.
enum class NatpyOrderOp { Lt, Le, Gt, Ge };

inline const char* natpy_order_op_symbol(NatpyOrderOp op) {
    switch (op) {
        case NatpyOrderOp::Lt: return "<";
        case NatpyOrderOp::Le: return "<=";
        case NatpyOrderOp::Gt: return ">";
        default: return ">=";
    }
}

template <typename T>
bool natpy_dataclass_field_order(NatpyOrderOp op, const T& a, const T& b) {
    if constexpr (requires { a.has_value(); *a; }) {
        if (!a.has_value() || !b.has_value()) {
            natpy_throw_type_error(std::string("'") + natpy_order_op_symbol(op) + "' not supported with None");
        }
        return natpy_dataclass_field_order(op, *a, *b);
    } else if constexpr (requires { a.is_none(); a.unwrap(); }) {
        if (a.is_none() || b.is_none()) {
            natpy_throw_type_error(std::string("'") + natpy_order_op_symbol(op) + "' not supported with None");
        }
        return natpy_dataclass_field_order(op, a.unwrap(), b.unwrap());
    } else if constexpr (requires { a < b; a <= b; a > b; a >= b; }) {
        switch (op) {
            case NatpyOrderOp::Lt: return a < b;
            case NatpyOrderOp::Le: return a <= b;
            case NatpyOrderOp::Gt: return a > b;
            default: return a >= b;
        }
    } else {
        natpy_throw_type_error(std::string("'") + natpy_order_op_symbol(op) + "' not supported by dataclass field");
    }
}

template <typename... Ts, size_t... Is>
bool natpy_dataclass_order_impl(NatpyOrderOp op, const std::tuple<Ts...>& l, const std::tuple<Ts...>& r,
                                std::index_sequence<Is...>) {
    bool decided = false;
    bool result = false;
    auto step = [&](const auto& a, const auto& b) {
        if (decided || natpy_dataclass_field_eq(a, b)) return;
        decided = true;
        result = natpy_dataclass_field_order(op, a, b);
    };
    (step(std::get<Is>(l), std::get<Is>(r)), ...);
    if (decided) return result;
    return op == NatpyOrderOp::Le || op == NatpyOrderOp::Ge;
}

// `self`/`other` are `std::tie(...)` of the compared fields, in declaration order.
template <typename... Ts>
bool natpy_dataclass_order(NatpyOrderOp op, const std::tuple<Ts...>& l, const std::tuple<Ts...>& r) {
    return natpy_dataclass_order_impl(op, l, r, std::index_sequence_for<Ts...>{});
}

// The peer a synthesized dataclass dunder compares against: `other` only when its runtime class is
// exactly `self`'s (CPython's `other.__class__ is self.__class__`), else nullptr.
template <typename C>
C* natpy_dataclass_peer(C* self, object* other) {
    if (other == nullptr || other->__natpy_ti__()->id != self->__natpy_ti__()->id) return nullptr;
    return natpy_try_cast<C>(other);
}

#if defined(NATPY_RT_NO_GC)

template <typename T>
inline constexpr bool natpy_is_ref_handle_v = false;
template <typename X>
inline constexpr bool natpy_is_ref_handle_v<Ref<X>> = true;
template <typename X>
inline constexpr bool natpy_is_ref_handle_v<NullableRef<X>> = true;

// `std::vector<bool>` packs bits whatever its allocator, and only the standard one's reference type is known elsewhere.
template <typename T>
using ValueListStorage = std::conditional_t<
    std::is_same_v<T, bool>, std::vector<T>,
    std::conditional_t<std::is_trivially_destructible_v<T>, std::vector<T, small_alloc::Allocator<T>>,
                       release::Container<std::vector<T, small_alloc::Allocator<T>>>>>;

// A list of handles shares one untyped vector implementation (detail/ref_list_storage.h).
template <typename T>
using ListStorage = std::conditional_t<natpy_is_ref_handle_v<T>, RefListStorage<T>, ValueListStorage<T>>;

template <typename K, typename V>
using MapStorage = release::Container<
    std::unordered_map<K, V, PythonHasher, PythonEquator, small_alloc::Allocator<std::pair<const K, V>>>>;

template <typename T>
using SetStorage =
    release::Container<std::unordered_set<T, PythonHasher, PythonEquator, small_alloc::Allocator<T>>>;

#else

template <typename T>
using ListStorage = sgcl::vector<T>;

template <typename K, typename V>
using MapStorage = sgcl::unordered_map<K, V, PythonHasher, PythonEquator>;

template <typename T>
using SetStorage = sgcl::unordered_map<T, natpy_rt_detail::GcSetMarker, PythonHasher, PythonEquator>;

#endif

// The items of a list being sorted, out of it until the sort ends, so that a key function or a `__lt__` that reads the
// list finds it empty, as in CPython. They go back however the sort ends; what the program put there meanwhile goes.
template <typename Storage>
class SortedItems {
public:
    explicit SortedItems(Storage& home) : home_(home) { items.swap(home_); }
    SortedItems(const SortedItems&) = delete;
    SortedItems& operator=(const SortedItems&) = delete;
    ~SortedItems() { home_.swap(items); }
    bool home_changed() const noexcept { return home_.capacity() != 0; }

    Storage items;

private:
    Storage& home_;
};

// Puts at each `i` the item that is at `from(i)`, a permutation in `n` places it may write over.
template <typename Storage, typename From>
void natpy_apply_order(Storage& items, size_t n, From from) {
    for (size_t i = 0; i < n; ++i) {
        if (from(i) == i) continue;
        typename Storage::value_type held(std::move(items[i]));
        size_t at = i;
        while (from(at) != i) {
            const size_t next = from(at);
            items[at] = std::move(items[next]);
            from(at) = at;
            at = next;
        }
        items[at] = std::move(held);
        from(at) = at;
    }
}

// Sorts `first..last` by PythonLess of `key_of` each, equal ones staying as they were, in `reverse` too.
template <typename It, typename KeyOf>
void natpy_stable_sort(It first, It last, bool reverse, KeyOf key_of) {
    using T = typename std::iterator_traits<It>::value_type;
    if (reverse) {
        std::stable_sort(first, last, [&](const T& x, const T& y) { return PythonLess{}(key_of(y), key_of(x)); });
    } else {
        std::stable_sort(first, last, [&](const T& x, const T& y) { return PythonLess{}(key_of(x), key_of(y)); });
    }
}

// A stable merge sort of `at[0..n)`, through a `spare` of half the size. It asks `less` for about n log2(n) - n answers, and
// for about n of a sequence already in order; `std::stable_sort` may compare every pair of a short run.
template <typename P, typename Less>
void natpy_merge_sort(P* at, size_t n, P* spare, const Less& less) {
    if (n <= 6) {
        for (size_t i = 1; i < n; ++i) {
            const P held = at[i];
            size_t j = i;
            for (; j > 0 && less(held, at[j - 1]); --j) at[j] = at[j - 1];
            at[j] = held;
        }
        return;
    }
    const size_t half = n / 2;
    natpy_merge_sort(at, half, spare, less);
    natpy_merge_sort(at + half, n - half, spare, less);
    if (!less(at[half], at[half - 1])) return;
    std::copy(at, at + half, spare);
    size_t left = 0, right = half, out = 0;
    // A loop for each side: a branch, which the processor guesses past to load the next keys, where a choice of one of the
    // two would wait for every key.
    while (right < n) {
        while (!less(at[right], spare[left])) {
            at[out++] = spare[left++];
            if (left == half) return;
        }
        do at[out++] = at[right++];
        while (right < n && less(at[right], spare[left]));
    }
    std::copy(spare + left, spare + half, at + out);
}

// Where a sort finds one of its keys, and which it is.
template <typename K>
struct SortSlot {
    const K* slot;
    size_t at;
    SortSlot() = default;
    SortSlot(const K& key, size_t i) noexcept : slot(&key), at(i) {}
    const K& key() const noexcept { return *slot; }
};
#if defined(NATPY_RT_NO_GC)
// A handle is one pointer, compared from a copy of its bits: one load less for each of its keys.
template <typename K>
    requires natpy_is_ref_handle_v<K>
struct SortSlot<K> {
    void* bits;
    size_t at;
    SortSlot() = default;
    SortSlot(const K& key, size_t i) noexcept : at(i) { std::memcpy(&bits, static_cast<const void*>(&key), sizeof(bits)); }
    const K& key() const noexcept { return reinterpret_cast<const K&>(bits); }
};
#endif

// Sorts `items` as the values `keys[i]` say. Only slots move while a `__lt__` may run: an exception from one leaves every
// item where it was.
template <typename Storage, typename Keys>
void natpy_sort_by(Storage& items, const Keys& keys, bool reverse) {
    using Slot = SortSlot<typename Keys::value_type>;
    const size_t n = items.size();
    if (n < 2) return;
    std::vector<Slot> slots(n + n / 2);
    for (size_t i = 0; i < n; ++i) slots[i] = Slot(keys[i], i);
    if (reverse) {
        natpy_merge_sort(slots.data(), n, slots.data() + n,
                         [](const Slot& x, const Slot& y) { return PythonLess{}(y.key(), x.key()); });
    } else {
        natpy_merge_sort(slots.data(), n, slots.data() + n,
                         [](const Slot& x, const Slot& y) { return PythonLess{}(x.key(), y.key()); });
    }
    natpy_apply_order(items, n, [&](size_t i) -> size_t& { return slots[i].at; });
}

// Sorts `items` by themselves, under the same rule.
template <typename Storage>
void natpy_sort_by_itself(Storage& items, bool reverse) {
    natpy_sort_by(items, items, reverse);
}
#if defined(NATPY_RT_NO_GC)
// The bits of handles can be put back in another order, with no count changed.
template <typename R>
void natpy_sort_by_itself(RefListStorage<R>& items, bool reverse) {
    const size_t n = items.size();
    if (n < 2) return;
    std::vector<void*> bits(n + n / 2);
    std::memcpy(bits.data(), static_cast<const void*>(items.data()), n * sizeof(void*));
    const auto less = [](void* const& x, void* const& y) {
        return PythonLess{}(reinterpret_cast<const R&>(x), reinterpret_cast<const R&>(y));
    };
    if (reverse) {
        natpy_merge_sort(bits.data(), n, bits.data() + n, [&](void* const& x, void* const& y) { return less(y, x); });
    } else {
        natpy_merge_sort(bits.data(), n, bits.data() + n, less);
    }
    std::memcpy(static_cast<void*>(items.data()), bits.data(), n * sizeof(void*));
}
#endif

// Numbers and fixed tuples of them: comparing two runs no code of the program's, and moving one costs nothing.
template <typename T>
inline constexpr bool natpy_sorts_in_place_v = std::is_arithmetic_v<T>;
template <typename... Ts>
inline constexpr bool natpy_sorts_in_place_v<std::tuple<Ts...>> = (natpy_sorts_in_place_v<Ts> && ...);

// `list.sort()`.
template <typename Storage>
void natpy_sort_items(Storage& storage, bool reverse) {
    using T = typename Storage::value_type;
    if constexpr (natpy_sorts_in_place_v<T>) {
        natpy_stable_sort(storage.begin(), storage.end(), reverse, [](const T& x) -> const T& { return x; });
    } else if constexpr (NatpyPythonOrderable<T>) {
        bool changed;
        {
            SortedItems<Storage> sorted(storage);
            natpy_sort_by_itself(sorted.items, reverse);
            changed = sorted.home_changed();
        }
        if (changed) natpy_throw_value_error("list modified during sort");
    } else if (storage.size() > 1) {
        natpy_throw_unorderable<T>();
    }
}

// `list.sort(key=...)`: `key` is called once for each item, in order, before anything moves.
template <typename U, typename Storage, typename Key>
void natpy_sort_items_by_key(Storage& storage, const Key& key, bool reverse) {
    bool changed;
    {
        SortedItems<Storage> sorted(storage);
        const size_t n = sorted.items.size();
        if constexpr (std::is_arithmetic_v<U>) {
            std::vector<std::pair<U, size_t>> keyed;
            keyed.reserve(n);
            for (size_t i = 0; i < n; ++i) keyed.emplace_back(key(sorted.items[i]), i);
            natpy_stable_sort(keyed.begin(), keyed.end(), reverse, [](const auto& k) { return k.first; });
            natpy_apply_order(sorted.items, n, [&](size_t i) -> size_t& { return keyed[i].second; });
        } else {
            ListStorage<U> keys;
            keys.reserve(n);
            for (size_t i = 0; i < n; ++i) keys.push_back(key(sorted.items[i]));
            if constexpr (NatpyPythonOrderable<U>) {
                natpy_sort_by(sorted.items, keys, reverse);
            } else if (n > 1) {
                natpy_throw_unorderable<U>();
            }
        }
        changed = sorted.home_changed();
    }
    if (changed) natpy_throw_value_error("list modified during sort");
}

// Where an iterator over a `dict` (`D`), its values or its items stands; it keeps the dict alive.
template <typename D>
class DictCursor {
public:
    explicit DictCursor(Ref<D> source) : source_(std::move(source)), at_(source_->begin()) {}

    bool advance() {
        if (!started_) {
            started_ = true;
        } else if (at_ != source_->end()) {
            ++at_;
        }
        return at_ != source_->end();
    }
    const auto& entry() const { return *at_; }

private:
    Ref<D> source_;
    decltype(std::declval<D&>().begin()) at_;
    bool started_ = false;
};

// Room for `n` entries in a MapStorage/SetStorage, where the backend's map can reserve (sgcl's cannot).
template <typename Storage>
void natpy_hashed_reserve(Storage& storage, size_t n) {
    if constexpr (requires { storage.reserve(n); }) storage.reserve(n);
}

// A display (`[a, b]`, `{k: v}`): a new container `C` of `items`, evaluated in order.
template <typename C>
Ref<C> natpy_display(std::initializer_list<typename C::natpy_item> items) {
    return natpy_make_ref<C>(items);
}

// The `str` literals of one display, which `texts()` gives, as objects of the class `S`: one instantiation for all of
// them. Each is made once, as a literal written by itself is (string.h). A `ListStorage` of them would bring the code that
// grows one into every object file that has such a display.
template <typename S, typename Texts>
const std::vector<Ref<S>>& natpy_literals(Texts texts) {
    // natpy-state: immutable objects; CPython promises nothing about a literal's identity
    static const auto* const values = [&] {
        auto* made = new std::vector<Ref<S>>();
        made->reserve(texts().size());
        for (const auto& text : texts()) made->push_back(natpy_make_ref<S>(text));
        return made;
    }();
    return *values;
}

// Room in a list for the items a comprehension will append, one for each of `[start, stop)`. Only a hint: the loop may
// end early or its source may change, so what it reserves is bounded, and past the bound growing costs little per item.
template <typename List>
void natpy_reserve_items(List& out, int64_t start, int64_t stop) {
    constexpr uint64_t kMost = 1024;
    if (start >= stop) return;
    out.natpy_reserve(static_cast<size_t>(std::min(static_cast<uint64_t>(stop) - static_cast<uint64_t>(start), kMost)));
}

// Appends `item`, which is no element of `out` itself. A full list grows from 4 items by doubling: most lists are short,
// and each step costs an allocation and a move of every item.
template <typename Storage>
void natpy_append_item(Storage& out, typename Storage::value_type&& item) {
    const size_t n = out.size();
    if (n == out.capacity()) out.reserve(n < 2 ? 4 : n * 2);
    out.push_back(std::move(item));
}

// Appends `item` `times` times to `out`, growing it once.
template <typename Storage>
void natpy_append_filled(Storage& out, const typename Storage::value_type& item, size_t times) {
    using T = typename Storage::value_type;
    if (times == 0) return;
#if defined(NATPY_RT_NO_GC)
    if constexpr (requires { out.append_repeated_slot(item, times); }) {
        out.reserve(out.size() + times);  // may throw: before any reference is counted
        natpy_retain_repeats(item, times);
        out.append_repeated_slot(item, times);
        return;
    }
#endif
    if constexpr (std::is_default_constructible_v<T>) {  // resize() needs it, even with a value to copy
        out.resize(out.size() + times, item);
    } else {
        out.reserve(out.size() + times);
        for (size_t i = 0; i < times; ++i) out.push_back(item);
    }
}

// Appends the items of `src` `times` times to `out`, which may be `src` itself (`xs *= n`), growing it once: the
// core of sequence repetition. The caller has checked the total with natpy_repeated_len.
template <typename Storage>
void natpy_append_repeated(Storage& out, const Storage& src, size_t times) {
    using T = typename Storage::value_type;
    const size_t k = src.size();
    if (k == 0 || times == 0) return;
    if (k == 1) {
        const T item = src[0];
        natpy_append_filled(out, item, times);
        return;
    }
    const size_t at = out.size();
    const size_t total = at + k * times;
#if defined(NATPY_RT_NO_GC)
    if constexpr (requires { out.append_repeated_slots(src, times); }) {
        out.reserve(total);  // may throw: before any reference is counted
        for (const T& item : src) natpy_retain_repeats(item, times);
        out.append_repeated_slots(src, times);
        return;
    }
#endif
    if constexpr (std::is_trivially_copyable_v<T> && std::is_default_constructible_v<T> && !std::is_same_v<T, bool>) {
        out.resize(total);
        std::memcpy(static_cast<void*>(out.data() + at), src.data(), k * sizeof(T));
        natpy_fill_repeated(out.data() + at, k, total - at);
    } else {
        out.reserve(total);
        for (size_t r = 0; r < times; ++r) {
            for (size_t i = 0; i < k; ++i) out.push_back(src[i]);
        }
    }
}

// `list.buffer_info()`'s address: the first element of a ListStorage, contiguous on both backends.
// `list[bool]` raises on both, since the no-GC `std::vector<bool>` is bit-packed and has no data().
template <typename Storage>
int64_t natpy_list_buffer_address(Storage& storage) {
    if constexpr (std::is_same_v<typename Storage::value_type, bool>) {
        natpy_throw_type_error("list[bool] has no contiguous buffer");
    } else {
        return static_cast<int64_t>(reinterpret_cast<intptr_t>(storage.data()));
    }
}

// Wraps SetStorage<T>'s begin()/end() so both backends yield T directly: the
// --no-gc backend's std::unordered_set iterator already does; the GC
// backend's sgcl::unordered_map-based storage needs the key-only
// GcSetIterator adapter (detail/gc_set_adapter.h) to match. Used by
// `set[T]`/`frozenset[T]`'s own class-body `__emit_cpp__` (natpy_stdlib/
// builtins.py) for their internal begin()/end() members, and by
// `set_iterator[T]`'s raw storage-iterator field.
template <typename Storage>
auto natpy_set_storage_begin(Storage& storage) {
#if defined(NATPY_RT_NO_GC)
    return storage.begin();
#else
    return natpy_rt_detail::GcSetIterator<typename Storage::iterator>(storage.begin());
#endif
}

template <typename Storage>
auto natpy_set_storage_end(Storage& storage) {
#if defined(NATPY_RT_NO_GC)
    return storage.end();
#else
    return natpy_rt_detail::GcSetIterator<typename Storage::iterator>(storage.end());
#endif
}

// `clear()` of a container: under --no-gc the items leave it before they are released, since a `__del__` may read it.
template <typename Storage>
void natpy_clear(Storage& storage) noexcept {
#if defined(NATPY_RT_NO_GC)
    Storage removed;
    removed.swap(storage);
    removed.clear();
    if (storage.empty()) storage.swap(removed);  // keeps the capacity
#else
    storage.clear();
#endif
}

} // namespace rt
} // namespace NatPy

// bytes/bytearray core (collections.md §8): `bytearray`/`bytes` are real,
// stdlib-compiled Python classes (natpy_stdlib/builtins.py). `bytearray`'s
// raw storage field is `ListStorage<uint8_t>` (this header's own generic
// alias, just above), declared via that class's own class-body
// `__emit_cpp__` block -- no bespoke byte-storage primitive needed.

