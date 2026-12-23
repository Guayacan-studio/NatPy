#pragma once

#include <optional>
#include <tuple>
#include <type_traits>
#include <utility>

namespace NatPy {
namespace rt {

template <typename T>
inline constexpr bool natpy_is_std_optional_v = false;
template <typename U>
inline constexpr bool natpy_is_std_optional_v<std::optional<U>> = true;

// Tag selecting a storage type's *empty state* -- the value a class field
// holds between the C++ constructor's member-initializer list and the
// `__init__` body statement that actually assigns it
// (docs/01-type-system/classes-inheritance.md, "late-initialized fields").
// Python's `__init__` is an ordinary method body, so a field's first
// assignment can sit behind a guard, inside a branch, or after any number of
// unrelated statements; C++ demands every member be initialized before the
// body opens. A field whose real value can't be computed that early is
// constructed empty here and assigned later, in source order.
struct LateInit {};

template <typename T>
T natpy_late_init_value();

namespace late_init_detail {

template <typename T>
struct always_false : std::false_type {};

// A std::tuple is the one storage shape that is neither default-constructible
// nor LateInit-constructible when it holds a `Ref<T>`; build it element-wise.
template <typename T>
struct tuple_late_init {
    static constexpr bool is_tuple = false;
};

template <typename... Ts>
struct tuple_late_init<std::tuple<Ts...>> {
    static constexpr bool is_tuple = true;
    static std::tuple<Ts...> make() { return std::tuple<Ts...>(natpy_late_init_value<Ts>()...); }
};

}  // namespace late_init_detail

// The empty state of storage type `T`: zero for a primitive, `None` for a
// `std::optional`/`NullableRef` slot, an empty `std::function`, a null handle
// for a `Ref<T>` (whose ordinary default constructor stays deleted --
// nullability.md), and element-wise/member-wise for a tuple or a
// `@value_type` struct. Never leaves storage uninitialized: a read before the
// assigning statement runs observes this defined empty state, never garbage.
template <typename T>
T natpy_late_init_value() {
    // The LateInit-tag constructor, when `T` has one, is checked FIRST --
    // ahead of ordinary default-constructibility. `T{}` is value-
    // initialization: for a class whose default constructor is not
    // user-provided (an `= default`, like `NullableRef<T>`'s), that first
    // zero-initializes the whole object and only then runs the constructor.
    // Under the SGCL backend, an intervening zero-init between an enclosing
    // `make_tracked<Owner>()` poisoning a field's memory (to detect which
    // offsets a nested tracked_ptr construction claims) and the field's own
    // constructor actually running overwrites that poison first -- the
    // field's tracked_ptr never sees it was born inside the owner's
    // allocation range, registers itself on SGCL's external-heap fallback
    // path instead of as an inline child pointer, and the collector then
    // never marks through it: a live field silently becomes GC garbage the
    // next time a collection runs. `T(LateInit{})` is ordinary direct-
    // initialization -- no zero-init step -- so it doesn't have this hazard;
    // every LateInit-tag constructor (Ref<T>, NullableRef<T>) is written to
    // reach the field's genuine empty state the same way either constructor
    // would, so preferring it changes no observable value, only how it gets
    // there.
    if constexpr (std::is_constructible_v<T, LateInit>) {
        return T(LateInit{});
    } else if constexpr (std::is_default_constructible_v<T>) {
        return T{};
    } else if constexpr (late_init_detail::tuple_late_init<T>::is_tuple) {
        return late_init_detail::tuple_late_init<T>::make();
    } else {
        static_assert(late_init_detail::always_false<T>::value,
                      "NatPy: this field's storage type has no empty state to late-initialize from");
    }
}

}  // namespace rt
}  // namespace NatPy
