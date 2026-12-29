#pragma once

// NatPy Type Info (NTI): the per-class runtime type metadata behind `isinstance`, narrowing, `cast`, unboxing and
// `type(x)` -- O(1) tests against compile-time ids, with no C++ RTTI (docs/01-type-system/runtime-type-info.md).
//
// A class takes part by declaring, next to its base clause:
//   static constexpr uint64_t natpy_type_id;        // natpy_type_hash("module.Qualname") / natpy_type_mix(...)
//   static constexpr bool natpy_primary;             // on the primary chain: a stateful class (§1), or a descriptor of one
//   using natpy_bases = natpy_type_list<B, I...>;   // its direct bases (optional: none)
//   static constexpr const char* natpy_qualname;     // optional, for messages
//   static constexpr uint32_t natpy_type_flags;      // optional NATPY_TI_* kind bits (view, tuple, ...)
//   static constexpr uint64_t natpy_type_origin;     // optional, generic origin id (collision check)
//   using natpy_type_args = natpy_type_list<T...>;  // optional, generic arguments (collision check)
// and overriding `__natpy_ti__` with NATPY_RT_TYPE_INFO(D) when it can be instantiated.
//
// Stateful classes form the primary chain: a fixed display indexed by depth. Stateless ones (interfaces, field-less
// mixins) live in a slot-hashed secondary table. Every pointer adjustment is a delta from the object's `object`
// subobject, recorded the first time a lookup meets an object of the concrete class (§4).

#include <algorithm>
#include <array>
#include <atomic>
#include <bit>
#include <concepts>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <optional>
#include <string>
#include <tuple>
#include <type_traits>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "export.h"
#include "function.h"
#include "type_id.h"

namespace NatPy {
namespace builtins {
class str;
template <typename T>
class _Set;
}
namespace rt {

class type;
struct NatpyItemSink;
enum class NatpyItems : unsigned char;

inline constexpr size_t kNatpyDisplaySize = 8;

struct NatpyDisplayEntry {
    std::atomic<uint64_t> id{0};  // 0 until bound; release-stored after `delta`
    int32_t delta = 0;
};

struct NatpySecondaryEntry {
    uint64_t id = 0;
    int32_t delta = 0;
};

class type;

// A class's `object`-level dispatch (`object::__class__()`, `natpy_dynamic_*`), each entry taking the complete object.
// A table per most-derived class, which `__natpy_ti__` hands out, instead of `object` virtuals: each override of a
// virtual-base member costs a virtual thunk in every class (runtime-type-info.md §3a).
struct NatpyDynOps {
    type* (*cls)(void* self);  // a class object its own static or the class registry keeps alive
    std::string (*repr)(void* self);
    std::string (*str)(void* self);
    std::string (*format)(void* self, std::string_view spec);
    int (*eq)(void* self, object* other);  // 0 or 1, -1 when its `==` takes no such operand
    size_t (*hash)(void* self);
    bool (*truthy)(void* self);  // null: every instance is true
    NatpyItems (*items)(void* self, NatpyItemSink& sink);  // null: no builtin container
    // Its comparison dunder `op` (a NATPY_BELOW_* bit): 0 or 1, -1 when it declares none that takes `other`. Null for a
    // class outside the hierarchies that dispatch comparisons (classes-inheritance.md §5e).
    int (*compare)(void* self, object* other, unsigned op);
    bool eq_is_identity;  // `==` is `object`'s own, which runs none of the user's code
    bool eq_takes_none;  // `==` may answer for None: any other is not asked
    bool eq_is_builtin;  // `==` of a number or a str, which runs none of the user's code either
};

struct alignas(64) TypeInfo {
    // First cache line: what an exact test and a secondary lookup read.
    uint64_t id;
    std::atomic<uint32_t> flags;
    uint8_t n_display;  // the concrete type's primary-chain length (depth + 1)
    uint8_t pad_ = 0;
    uint16_t n_secondary;
    std::atomic<uint64_t> secondary_bitmap{0};  // bit (id & 63) per secondary entry; 0 until bound
    uint64_t collision_bitmap;                   // slots holding more than one entry (the rest sit in the overflow)
    NatpySecondaryEntry* secondary;              // one entry per occupied slot, by slot, then the overflow
    NatpyDisplayEntry* deep;                     // display entries at depth >= kNatpyDisplaySize
    const char* qualname;
    // An erased generic's class object (`natpy_generic_class_of`): the registry's handle, null until first asked.
    mutable std::atomic<const void*> cls{nullptr};
    // Primary display: a lookup at a constant depth touches only its own entry.
    NatpyDisplayEntry display[kNatpyDisplaySize];
    // Cold: the collision check's structural signature.
    uint64_t origin;
    const uint64_t* args;
    uint32_t n_args;
    // Cold: the class's ancestry by id alone, constant from the start (no binding): the display ids, root first, and
    // the secondary bitmap. `issubclass` reads these; it has no object to bind deltas from (§5).
    const uint64_t* chain_ids;
    uint64_t secondary_slots;

    constexpr TypeInfo(uint64_t id_, uint32_t flags_, uint8_t n_display_, uint16_t n_secondary_, uint64_t collision_,
                       const char* qualname_, uint64_t origin_, uint32_t n_args_,
                       uint64_t secondary_slots_) noexcept
        : id(id_),
          flags(flags_),
          n_display(n_display_),
          n_secondary(n_secondary_),
          collision_bitmap(collision_),
          secondary(nullptr),
          deep(nullptr),
          qualname(qualname_),
          origin(origin_),
          args(nullptr),
          n_args(n_args_),
          chain_ids(nullptr),
          secondary_slots(secondary_slots_) {}
    TypeInfo(const TypeInfo&) = delete;
    TypeInfo& operator=(const TypeInfo&) = delete;

    uint8_t depth() const noexcept { return static_cast<uint8_t>(n_display - 1); }
    bool stateless() const noexcept { return (flags.load(std::memory_order_relaxed) & NATPY_TI_STATELESS) != 0; }
};

// Registers a newly bound type with the process-wide id table and aborts on a 64-bit id collision between two
// structurally different types. Defined by the `builtins` owner (detail/state_impl.h).
NATPY_RT_API void natpy_rt_register_type(const TypeInfo& ti) noexcept;

// ---- Type ids of the runtime's composite type arguments (the scalars' are in type_id.h) ------------------------

template <class T>
struct natpy_type_id_trait<Ref<T>> : natpy_type_id_trait<T> {};
template <class T>
struct natpy_type_id_trait<NullableRef<T>> {
    static constexpr uint64_t value =
        natpy_type_mix(natpy_type_hash("typing.Optional"), natpy_type_id_trait<std::remove_cv_t<T>>::value);
};
template <class T>
struct natpy_type_id_trait<std::optional<T>> {
    static constexpr uint64_t value =
        natpy_type_mix(natpy_type_hash("typing.Optional"), natpy_type_id_trait<std::remove_cv_t<T>>::value);
};
template <class... Ts>
struct natpy_type_id_trait<std::tuple<Ts...>> {
    static constexpr uint64_t value =
        natpy_type_mix(natpy_type_hash("builtins.tuple"), natpy_type_id_trait<std::remove_cv_t<Ts>>::value...);
};

template <class R, class... A>
struct natpy_type_id_trait<std::function<R(A...)>> {
    static constexpr uint64_t value =
        natpy_type_mix(natpy_type_hash("typing.Callable"), natpy_type_id_trait<std::remove_cvref_t<R>>::value,
                       natpy_type_id_trait<std::remove_cvref_t<A>>::value...);
};
template <class R, class... A>
struct natpy_type_id_trait<Function<R(A...)>> : natpy_type_id_trait<std::function<R(A...)>> {};
template <class T, class A>
struct natpy_type_id_trait<std::vector<T, A>> {
    static constexpr uint64_t value = natpy_type_mix(natpy_type_hash("std.vector"), natpy_type_id_trait<T>::value);
};
template <class K, class V, class H, class E, class A>
struct natpy_type_id_trait<std::unordered_map<K, V, H, E, A>> {
    static constexpr uint64_t value =
        natpy_type_mix(natpy_type_hash("std.unordered_map"), natpy_type_id_trait<K>::value, natpy_type_id_trait<V>::value);
};
template <class K, class H, class E, class A>
struct natpy_type_id_trait<std::unordered_set<K, H, E, A>> {
    static constexpr uint64_t value =
        natpy_type_mix(natpy_type_hash("std.unordered_set"), natpy_type_id_trait<K>::value);
};

// ---- Compile-time layout ------------------------------------------------------------------------------------------

// A class whose items `==` and json read: a builtin container, or a mapping or set of the user's own.
template <typename T>
T natpy_set_item(NatPy::builtins::_Set<T>* set);
template <typename D>
concept NatpyPutsItems = requires(D& x, NatpyItemSink& sink) { x.natpy_put_items(sink); };
template <typename D>
concept NatpyHasItems = NatpyPutsItems<D> || requires(D* x) { natpy_set_item(x); };
// Whether a `D` puts its items: what a class written in C++ (`Own`) does by itself, any other through the protocol.
template <typename D, bool Own>
concept NatpyPutsItemsAs = (Own && requires(D& x, NatpyItemSink& sink) { x.natpy_own_items(sink); }) ||
                           (!Own && NatpyHasItems<D>);
template <typename D>
NatpyItems natpy_items_into(D& x, NatpyItemSink& sink) {
    if constexpr (NatpyPutsItems<D>) {
        return x.natpy_put_items(sink);
    } else {
        for (auto it = x.__iter__(); it->__next__();) natpy_put_item(sink, it->__value__());
        return NatpyItems::Set;
    }
}

namespace ti_detail {

template <class L, class R>
struct concat;
template <class... A, class... B>
struct concat<natpy_type_list<A...>, natpy_type_list<B...>> {
    using type = natpy_type_list<A..., B...>;
};
template <class... Ls>
struct concat_all {
    using type = natpy_type_list<>;
};
template <class L, class... Rest>
struct concat_all<L, Rest...> {
    using type = typename concat<L, typename concat_all<Rest...>::type>::type;
};

template <class L>
struct size;
template <class... Ts>
struct size<natpy_type_list<Ts...>> {
    static constexpr size_t value = sizeof...(Ts);
};

template <class T>
struct bases_of {
    using type = natpy_type_list<>;
};
template <class T>
    requires requires { typename T::natpy_bases; }
struct bases_of<T> {
    using type = typename T::natpy_bases;
};

template <class D>
struct display;

// The longer of two primary chains (a stateless base's chain is a prefix of every chain below it).
template <class L, class R>
using longer = std::conditional_t<(size<R>::value > size<L>::value), R, L>;

// The primary chain a base list contributes: the primary base's, or the longest of the stateless bases' own.
template <class L>
struct base_chain {
    using type = natpy_type_list<object>;
};
template <class B, class... Rest>
struct base_chain<natpy_type_list<B, Rest...>> {
    static_assert(!(B::natpy_primary && (false || ... || Rest::natpy_primary)),
                  "NatPy: a class has at most one primary base (classes-inheritance.md §1a)");
    using type = longer<typename display<B>::type, typename base_chain<natpy_type_list<Rest...>>::type>;
};

// The primary chain, root (`object`) first; a stateless class's is its bases'.
template <class D>
struct display {
    using base = typename base_chain<typename bases_of<D>::type>::type;
    using type = std::conditional_t<D::natpy_primary, typename concat<base, natpy_type_list<D>>::type, base>;
};
template <>
struct display<object> {
    using type = natpy_type_list<object>;
};

// Every stateless ancestor (and the class itself when stateless), possibly repeated.
template <class D, class Bases = typename bases_of<D>::type>
struct secondary;
template <class D, class... Bs>
struct secondary<D, natpy_type_list<Bs...>> {
    using from_bases = typename concat_all<typename secondary<Bs>::type...>::type;
    using type =
        std::conditional_t<D::natpy_primary, from_bases, typename concat<from_bases, natpy_type_list<D>>::type>;
};
template <>
struct secondary<object, natpy_type_list<>> {
    using type = natpy_type_list<>;
};

template <class T>
constexpr uint32_t kind_flags_of() {
    uint32_t f = 0;
    if constexpr (requires { T::natpy_type_flags; }) f |= T::natpy_type_flags;
    if constexpr (!T::natpy_primary) f |= NATPY_TI_STATELESS;
    return f;
}
template <class T>
constexpr uint64_t origin_of() {
    if constexpr (requires { T::natpy_type_origin; }) {
        return T::natpy_type_origin;
    } else {
        return natpy_type_id_v<T>;
    }
}

template <class T>
struct args_of {
    using type = natpy_type_list<>;
};
template <class T>
    requires requires { typename T::natpy_type_args; }
struct args_of<T> {
    using type = typename T::natpy_type_args;
};

template <class L>
struct id_array;
template <class... Ts>
struct id_array<natpy_type_list<Ts...>> {
    static constexpr std::array<uint64_t, sizeof...(Ts)> value{natpy_type_id_v<Ts>...};
};

// The offset of each `Ts` subobject of the complete `d` from its `object` subobject, in one function: a function per
// (class, base) pair would be emitted once per pair in every TU that binds the class.
template <class D, class... Ts>
std::array<int32_t, sizeof...(Ts)> deltas_of(D* d, natpy_type_list<Ts...>) noexcept {
    const char* o = reinterpret_cast<const char*>(static_cast<object*>(d));
    return {static_cast<int32_t>(reinterpret_cast<const char*>(static_cast<Ts*>(d)) - o)...};
}

// The secondary table's placement: one entry per occupied slot, in slot order, then every colliding extra.
template <size_t N>
struct secondary_plan {
    size_t n = 0;
    uint64_t bitmap = 0;
    uint64_t collision = 0;
    std::array<uint64_t, N> ids{};
    std::array<size_t, N> source{};  // index into the raw (pre-dedup) list
};

template <size_t N>
constexpr secondary_plan<N> plan_secondary(const std::array<uint64_t, N>& raw) {
    secondary_plan<N> plan;
    std::array<size_t, N> unique{};
    size_t n_unique = 0;
    for (size_t i = 0; i < N; ++i) {
        bool seen = false;
        for (size_t j = 0; j < n_unique; ++j) seen = seen || raw[unique[j]] == raw[i];
        if (!seen) unique[n_unique++] = i;
    }
    size_t out = 0;
    for (unsigned slot = 0; slot < 64; ++slot) {  // first entry of each occupied slot
        for (size_t j = 0; j < n_unique; ++j) {
            if ((raw[unique[j]] & 63) != slot) continue;
            uint64_t bit = uint64_t{1} << slot;
            if ((plan.bitmap & bit) != 0) {
                plan.collision |= bit;
                continue;
            }
            plan.bitmap |= bit;
            plan.ids[out] = raw[unique[j]];
            plan.source[out++] = unique[j];
        }
    }
    for (unsigned slot = 0; slot < 64; ++slot) {  // the overflow: every later entry of a colliding slot
        if ((plan.collision & (uint64_t{1} << slot)) == 0) continue;
        bool first = true;
        for (size_t j = 0; j < n_unique; ++j) {
            if ((raw[unique[j]] & 63) != slot) continue;
            if (first) {
                first = false;
                continue;
            }
            plan.ids[out] = raw[unique[j]];
            plan.source[out++] = unique[j];
        }
    }
    plan.n = out;
    return plan;
}

template <class D>
struct layout {
    using display_list = typename display<D>::type;
    using secondary_list = typename secondary<D>::type;
    using args_list = typename args_of<D>::type;
    static constexpr size_t n_display = size<display_list>::value;
    static_assert(n_display <= 255, "NatPy: primary chain deeper than 255 classes");
    static constexpr size_t n_deep = n_display > kNatpyDisplaySize ? n_display - kNatpyDisplaySize : 0;
    static constexpr auto& display_ids = id_array<display_list>::value;
    static constexpr auto& raw_secondary_ids = id_array<secondary_list>::value;
    static constexpr auto plan = plan_secondary(raw_secondary_ids);
    static_assert(plan.n <= 0xffff, "NatPy: too many secondary bases");
    static constexpr auto& arg_ids = id_array<args_list>::value;
};

}  // namespace ti_detail

// The TypeInfo of `D` together with its tables, constant-initialized in every image that uses `D` (per-image copies
// agree: identity is the id, never the address).
[[noreturn]] inline void natpy_format_unsupported(const std::string& type_name);  // format_spec.h

// The operand of a comparison dunder whose parameter admits None and names a base of the operand's class
// (`other: object | None`): C++ does not chain Ref<T> -> Ref<U> -> NullableRef<U>.
template <typename T>
struct NatpyNullableOperand {
    const Ref<T>& ref;
    template <typename U>
        requires std::is_convertible_v<Ref<T>, Ref<U>>
    operator NullableRef<U>() const {
        return NullableRef<U>(Ref<U>(ref));
    }
};
// `self.operator OP(other)`, the class's own comparison dunder; no candidate where it takes no such operand.
#define NATPY_RT_CALL_COMPARISON(NAME, OP)                                              \
    template <typename T, typename U>                                                  \
        requires requires(T& t, const Ref<U>& o) { t.operator OP(o); }                 \
    NATPY_RT_FORCE_INLINE decltype(auto) NAME(T& self, const Ref<U>& other) {          \
        return self.operator OP(other);                                                \
    }                                                                                  \
    template <typename T, typename U>                                                  \
        requires(!requires(T& t, const Ref<U>& o) { t.operator OP(o); } &&             \
                 requires(T& t, NatpyNullableOperand<U> o) { t.operator OP(o); })      \
    NATPY_RT_FORCE_INLINE decltype(auto) NAME(T& self, const Ref<U>& other) {          \
        return self.operator OP(NatpyNullableOperand<U>{other});                       \
    }
NATPY_RT_CALL_COMPARISON(natpy_call_eq, ==)
NATPY_RT_CALL_COMPARISON(natpy_call_ne, !=)
NATPY_RT_CALL_COMPARISON(natpy_call_lt, <)
NATPY_RT_CALL_COMPARISON(natpy_call_le, <=)
NATPY_RT_CALL_COMPARISON(natpy_call_gt, >)
NATPY_RT_CALL_COMPARISON(natpy_call_ge, >=)
#undef NATPY_RT_CALL_COMPARISON

// Asked where the other operand turned out to be None. Neither side is an instance of the other's class.
template <typename T>
concept NatpyEqTakesNone = requires(T& t) {
    { t.operator==(nullptr) } -> std::same_as<bool>;
};

namespace ti_detail {
// `D`'s NatpyDynOps entries: its own hooks when `D` itself declares them (`using natpy_own_dyn = D;`: a box, a variance
// view), else the dunder-or-default helpers every compiled class used (repr.h, format_spec.h, collections.h).
template <class D>
consteval bool has_own_dyn() {
    if constexpr (requires { typename D::natpy_own_dyn; }) return std::is_same_v<typename D::natpy_own_dyn, D>;
    else return false;
}

template <class D>
consteval bool is_number_box() {
    if constexpr (has_own_dyn<D>() && requires(D& x) { x.value; }) return std::is_arithmetic_v<std::remove_cvref_t<decltype(std::declval<D&>().value)>>;
    else return false;
}

template <class D>
struct dyn_entries {
    static constexpr bool own = has_own_dyn<D>();
    static D* d(void* self) noexcept { return static_cast<D*>(self); }
    static type* cls(void* self) {
        if constexpr (own) return d(self)->natpy_own_class().operator->();
        else return D::s__class__().operator->();
    }
    // A class object (`type`'s table, which every class object shares) formats as `<class 'module.Name'>`.
    static constexpr bool is_class_object = std::is_same_v<D, type>;
    static std::string repr(void* self) {
        if constexpr (own) return d(self)->natpy_own_repr_utf8();
        else if constexpr (is_class_object) return natpy_repr_utf8(d(self));
        else return natpy_dynamic_repr_utf8_of(d(self));
    }
    static std::string str(void* self) {
        if constexpr (own) return d(self)->natpy_own_str_utf8();
        else if constexpr (is_class_object) return natpy_repr_utf8(d(self));
        else return natpy_dynamic_str_utf8_of(d(self));
    }
    static std::string format(void* self, std::string_view spec) {
        if constexpr (own) {
            return d(self)->natpy_own_format_utf8(spec);
        } else if constexpr (is_class_object) {
            if (!spec.empty()) natpy_format_unsupported("type");
            return natpy_repr_utf8(d(self));
        } else {
            return natpy_dynamic_format_utf8_of(d(self), spec);
        }
    }
    static int eq(void* self, object* other) {
        if constexpr (own) return d(self)->natpy_own_eq(other);
        else return natpy_eq_answer(d(self), other);
    }
    static constexpr bool eq_is_identity =
        !own && !requires(D& x, const Ref<D>& o) { { natpy_call_eq(x, o) } -> std::convertible_to<bool>; } &&
        !NatpyHasItems<D>;
    static constexpr bool eq_takes_none = [] {
        if constexpr (own) return !is_number_box<D>();
        else return NatpyEqTakesNone<D>;
    }();
    static constexpr bool eq_is_builtin = is_number_box<D>() || std::is_same_v<D, NatPy::builtins::str>;
    static size_t hash(void* self) {
        if constexpr (own) return d(self)->natpy_own_hash();
        else return natpy_dynamic_hash_of(d(self));
    }
    static bool truthy(void* self) {
        if constexpr (own) return d(self)->natpy_own_truthy();
        else if constexpr (requires(D& x) { x.__bool__(); }) return d(self)->__bool__();
        else return d(self)->__len__() != 0;
    }
    static constexpr bool has_truthy = own || requires(D& x) { x.__bool__(); } || requires(D& x) { x.__len__(); };
    static NatpyItems items(void* self, NatpyItemSink& sink) {
        if constexpr (own) return d(self)->natpy_own_items(sink);
        else return natpy_items_into(*d(self), sink);
    }
    static constexpr bool has_items = NatpyPutsItemsAs<D, own>;
};

// `D`'s comparison dunders for NatpyDynOps::compare: each called with `other` as the class its parameter names.
template <class D>
struct dyn_compare {
    template <class C, class R, class A>
    static A param_of(R (C::*)(A));
    template <class H>
    struct pointee { using type = D; };
    template <class U>
    struct pointee<Ref<U>> { using type = U; };
    template <class U>
    struct pointee<NullableRef<U>> { using type = U; };

    template <class Member, class Call>
    static int call(D* self, object* other, Member member, Call op) {
        using P = typename pointee<std::remove_cvref_t<decltype(param_of(member()))>>::type;
        P* const o = natpy_try_cast<P>(other);
        return o == nullptr ? -1 : static_cast<int>(op(*self, natpy_self_ref(o)));
    }
#define NATPY_RT_DYN_COMPARE(BIT, OP, CALL)                                                                            \
    if (op == BIT) {                                                                                                   \
        if constexpr (requires(D& x, const Ref<D>& o) { { CALL(x, o) } -> std::same_as<bool>; }) {                     \
            const auto run = [](D& x, const auto& o) { return CALL(x, o); };                                           \
            if constexpr (requires { param_of(&D::operator OP); }) {                                                   \
                return call(self, other, [] { return &D::operator OP; }, run);                                         \
            } else {                                                                                                   \
                return call(self, other, [] { return static_cast<bool (D::*)(Ref<D>)>(nullptr); }, run);               \
            }                                                                                                          \
        }                                                                                                              \
        return -1;                                                                                                     \
    }
    static int entry(void* p, object* other, unsigned op) {
        D* const self = static_cast<D*>(p);
        NATPY_RT_DYN_COMPARE(NATPY_BELOW_EQ, ==, natpy_call_eq)
        NATPY_RT_DYN_COMPARE(NATPY_BELOW_NE, !=, natpy_call_ne)
        NATPY_RT_DYN_COMPARE(NATPY_BELOW_LT, <, natpy_call_lt)
        NATPY_RT_DYN_COMPARE(NATPY_BELOW_LE, <=, natpy_call_le)
        NATPY_RT_DYN_COMPARE(NATPY_BELOW_GT, >, natpy_call_gt)
        NATPY_RT_DYN_COMPARE(NATPY_BELOW_GE, >=, natpy_call_ge)
        return -1;
    }
#undef NATPY_RT_DYN_COMPARE
};
// The orderings a value type declares, for its box: two boxes of the one type.
template <class T>
concept orders_values = requires(T& a, const T& b) { { a.operator<(b) } -> std::same_as<bool>; } ||
                        requires(T& a, const T& b) { { a.operator<=(b) } -> std::same_as<bool>; } ||
                        requires(T& a, const T& b) { { a.operator>(b) } -> std::same_as<bool>; } ||
                        requires(T& a, const T& b) { { a.operator>=(b) } -> std::same_as<bool>; };
template <class D>
int compare_boxes(void* p, object* other, unsigned op) {
    auto& a = static_cast<D*>(p)->value;
    D* const box = natpy_try_cast<D>(other);
    if (box == nullptr) return -1;
    const auto& b = box->value;
    if constexpr (requires { a.operator<(b); }) if (op == NATPY_BELOW_LT) return a.operator<(b);
    if constexpr (requires { a.operator<=(b); }) if (op == NATPY_BELOW_LE) return a.operator<=(b);
    if constexpr (requires { a.operator>(b); }) if (op == NATPY_BELOW_GT) return a.operator>(b);
    if constexpr (requires { a.operator>=(b); }) if (op == NATPY_BELOW_GE) return a.operator>=(b);
    return -1;
}
template <class D>
consteval auto compare_of() -> decltype(NatpyDynOps::compare) {
    if constexpr (has_own_dyn<D>() && requires(D& x) { requires orders_values<std::remove_cvref_t<decltype(x.value)>>; }) {
        return &compare_boxes<D>;
    } else
    if constexpr (requires { D::natpy_redefined_below; } || requires { D::natpy_orders; } || requires(D& x, const Ref<D>& o) { natpy_call_ne(x, o); }) {
        return &dyn_compare<D>::entry;
    } else {
        return nullptr;
    }
}

// An entry most classes lack: null, and never compiled, without it.
template <class D>
consteval auto truthy_of() -> decltype(NatpyDynOps::truthy) {
    if constexpr (dyn_entries<D>::has_truthy) return &dyn_entries<D>::truthy;
    else return nullptr;
}
template <class D>
consteval auto items_of() -> decltype(NatpyDynOps::items) {
    if constexpr (dyn_entries<D>::has_items) return &dyn_entries<D>::items;
    else return nullptr;
}

// `D`'s own table: a function-local static, for MSVC's sake (natpy_type_storage_of).
template <class D>
const NatpyDynOps* dyn_ops_table() noexcept {
    static constexpr NatpyDynOps ops{&dyn_entries<D>::cls, &dyn_entries<D>::repr, &dyn_entries<D>::str,
                                     &dyn_entries<D>::format, &dyn_entries<D>::eq, &dyn_entries<D>::hash,
                                     truthy_of<D>(), items_of<D>(), compare_of<D>(),
                                     dyn_entries<D>::eq_is_identity, dyn_entries<D>::eq_takes_none,
                                     dyn_entries<D>::eq_is_builtin};
    return &ops;
}

// `object`'s and `type`'s tables, defined once by the `builtins` owner (detail/state_impl.h); every class object
// shares `type`'s.
template <class D>
const NatpyDynOps* dyn_ops_of() noexcept {
    return dyn_ops_table<D>();
}
template <>
NATPY_RT_API const NatpyDynOps* dyn_ops_of<object>() noexcept;
template <>
NATPY_RT_API const NatpyDynOps* dyn_ops_of<type>() noexcept;

// What `D`'s `__natpy_ti__` hands out: a table and the object as that table's entries take it -- `D` itself, or its
// `type` subobject for a class object (a virtual base, so not at the complete object's address). Reached only from
// `__natpy_ti__`, so a table's entries are compiled where `D`'s vtable is, not wherever `D`'s TypeInfo is named.
template <class D>
void set_dyn_target(D* d, NatpyDynTarget& out) noexcept {
    if constexpr (!has_own_dyn<D>() && std::is_base_of_v<type, D> && !std::is_same_v<D, type>) {
        out.self = static_cast<type*>(d);
        out.ops = dyn_ops_of<type>();
    } else {
        out.self = d;
        out.ops = dyn_ops_of<D>();
    }
}
}  // namespace ti_detail

template <class D>
struct natpy_type_storage {
    using L = ti_detail::layout<D>;
    TypeInfo info;
    NatpySecondaryEntry secondary[L::plan.n + 1];
    NatpyDisplayEntry deep[L::n_deep + 1];
    uint64_t args[L::arg_ids.size() + 1];
    uint64_t chain[L::n_display];

    constexpr natpy_type_storage() noexcept
        : info(natpy_type_id_v<D>, NATPY_TI_UNBOUND | ti_detail::kind_flags_of<D>(),
               static_cast<uint8_t>(L::n_display), static_cast<uint16_t>(L::plan.n), L::plan.collision,
               natpy_ti_name<D>(), ti_detail::origin_of<D>(),
               static_cast<uint32_t>(L::arg_ids.size()), L::plan.bitmap),
          secondary{},
          deep{},
          args{},
          chain{} {
        for (size_t i = 0; i < L::plan.n; ++i) secondary[i].id = L::plan.ids[i];
        for (size_t i = 0; i < L::arg_ids.size(); ++i) args[i] = L::arg_ids[i];
        for (size_t i = 0; i < L::n_display; ++i) chain[i] = L::display_ids[i];
        info.secondary = secondary;
        info.deep = deep;
        info.args = args;
        info.chain_ids = chain;
    }
};

// A function-local static rather than a variable template: MSVC emits an instantiated variable template in every TU
// that names it, even from an inline function it never emits, and so every class's tables in each such TU
// (runtime-type-info.md §3).
template <class D>
inline natpy_type_storage<D>& natpy_type_storage_of() noexcept {
    // natpy-state: a per-image copy is intended; every copy binds to the same values (runtime-type-info.md §4).
    static constinit natpy_type_storage<D> storage{};
    return storage;
}

template <class D>
inline TypeInfo* natpy_type_info() noexcept {
    return &natpy_type_storage_of<D>().info;
}

// What binding `D` publishes beyond its deltas: constants of its layout, shared by every image.
struct NatpyBindPlan {
    const uint64_t* display_ids;
    size_t n_display;
    const size_t* secondary_source;  // per published secondary entry, its index into the raw (pre-dedup) list
    size_t n_secondary;
    uint64_t bitmap;
};

// Publishes `ti`'s deltas and matchable data once; a concurrent binder waits. Defined once, by the owner
// (detail/state_impl.h), so a class's binding costs its TUs only the delta computation below.
NATPY_RT_API void natpy_rt_bind_type(TypeInfo& ti, NatpyDisplayEntry* deep, NatpySecondaryEntry* secondary,
                                     const NatpyBindPlan& plan, const int32_t* display_deltas,
                                     const int32_t* secondary_deltas) noexcept;

// Records `D`'s deltas from a complete `D` (the first lookup that meets one), then publishes its matchable data.
// Every value written is the same in every image and on every run.
template <class D>
void natpy_bind_type(D* d) noexcept {
    using L = ti_detail::layout<D>;
    natpy_type_storage<D>& st = natpy_type_storage_of<D>();
    if ((st.info.flags.load(std::memory_order_acquire) & NATPY_TI_UNBOUND) == 0) return;
    const auto display_deltas = ti_detail::deltas_of(d, typename L::display_list{});
    const auto secondary_deltas = ti_detail::deltas_of(d, typename L::secondary_list{});
    static constexpr NatpyBindPlan plan{L::display_ids.data(), L::n_display, L::plan.source.data(), L::plan.n,
                                        L::plan.bitmap};
    natpy_rt_bind_type(st.info, st.deep, st.secondary, plan, display_deltas.data(), secondary_deltas.data());
}

// ---- Lookups ------------------------------------------------------------------------------------------------------

namespace ti_detail {

template <class T>
inline constexpr size_t depth_v = size<typename display<T>::type>::value - 1;

inline void* at(object* o, int32_t delta) noexcept { return reinterpret_cast<char*>(o) + delta; }

// `bm` is the published bitmap (an object test) or the constant one (an id-only test); the entries' ids are constant.
inline const NatpySecondaryEntry* find_secondary(const TypeInfo* ti, uint64_t id, uint64_t bm) noexcept {
    uint64_t bit = uint64_t{1} << (id & 63);
    if ((bm & bit) == 0) return nullptr;
    const NatpySecondaryEntry* e = ti->secondary + std::popcount(bm & (bit - 1));
    if (e->id == id) return e;
    if ((ti->collision_bitmap & bit) == 0) return nullptr;
    for (size_t i = static_cast<size_t>(std::popcount(bm)); i < ti->n_secondary; ++i) {
        if (ti->secondary[i].id == id) return ti->secondary + i;
    }
    return nullptr;
}

inline const NatpyDisplayEntry* display_at(const TypeInfo* ti, size_t depth) noexcept {
    if (depth < kNatpyDisplaySize) return ti->display + depth;
    return depth < ti->n_display ? ti->deep + (depth - kNatpyDisplaySize) : nullptr;
}

// `o`'s `T` subobject, or null: the hot path, with every target fact a constant. On a miss, `settled` says whether
// the miss is final: it read published data (a display id, a bitmap -- written once, never changed), or the
// target lies beyond the class's own chain. Otherwise the class may not have been bound when the loads ran.
template <class T>
inline void* lookup(object* o, const TypeInfo* ti, bool& settled) noexcept {
    constexpr uint64_t id = natpy_type_id_v<T>;
    if constexpr (T::natpy_primary) {
        constexpr size_t d = depth_v<T>;
        if constexpr (d < kNatpyDisplaySize) {
            const NatpyDisplayEntry& e = ti->display[d];
            uint64_t seen = e.id.load(std::memory_order_acquire);
            if (seen == id) return at(o, e.delta);
            settled = seen != 0 || d >= ti->n_display;
        } else if (const NatpyDisplayEntry* e = display_at(ti, d)) {
            uint64_t seen = e->id.load(std::memory_order_acquire);
            if (seen == id) return at(o, e->delta);
            settled = seen != 0;
        } else {
            settled = true;
        }
        return nullptr;
    } else {
        constexpr uint64_t bit = uint64_t{1} << (id & 63);
        uint64_t bm = ti->secondary_bitmap.load(std::memory_order_acquire);
        settled = bm != 0 || ti->n_secondary == 0;
        if ((bm & bit) == 0) return nullptr;
        const NatpySecondaryEntry* e = ti->secondary + std::popcount(bm & (bit - 1));
        if (e->id == id) return at(o, e->delta);
        if ((ti->collision_bitmap & bit) == 0) return nullptr;
        const NatpySecondaryEntry* x = find_secondary(ti, id, bm);
        return x != nullptr ? at(o, x->delta) : nullptr;
    }
}

// The same lookup against a target known only at run time (`isinstance(x, t)` with `t: type`).
inline void* lookup_dynamic(object* o, const TypeInfo* ti, const TypeInfo* target, bool& settled) noexcept {
    if (target->stateless()) {
        uint64_t bm = ti->secondary_bitmap.load(std::memory_order_acquire);
        settled = bm != 0 || ti->n_secondary == 0;
        const NatpySecondaryEntry* e = find_secondary(ti, target->id, bm);
        return e != nullptr ? at(o, e->delta) : nullptr;
    }
    const NatpyDisplayEntry* e = display_at(ti, target->depth());
    if (e == nullptr || target->depth() >= ti->n_display) {
        settled = true;
        return nullptr;
    }
    uint64_t seen = e->id.load(std::memory_order_acquire);
    if (seen == target->id) return at(o, e->delta);
    settled = seen != 0;
    return nullptr;
}

// After an unsettled miss: the object to look up again -- `o` itself once its type is bound (binding it first when
// needed), or a variance view's target.
inline object* retry_target(object* o, const TypeInfo* ti) noexcept;

template <class U>
inline object* as_object(U* p) noexcept {
    return const_cast<object*>(static_cast<const object*>(p));
}

}  // namespace ti_detail

// `p`'s `T` subobject when the object is a `T`, else null (null in, null out).
template <class T, class U>
inline T* natpy_try_cast(U* p) noexcept {
    object* o = p != nullptr ? ti_detail::as_object(p) : nullptr;
    // Bounded: a bind settles the next look, and a chain of views is short.
    for (int pass = 0; o != nullptr && pass < 8; ++pass) {
        const TypeInfo* ti = o->__natpy_ti__();
        bool settled = false;
        if (void* hit = ti_detail::lookup<T>(o, ti, settled)) return static_cast<T*>(hit);
        // A view publishes nothing and answers through its target (the VIEW bit is constant).
        if (settled && (ti->flags.load(std::memory_order_relaxed) & NATPY_TI_VIEW) == 0) return nullptr;
        o = ti_detail::retry_target(o, ti);
    }
    return nullptr;
}

template <class T, class U>
inline bool natpy_isa(U* p) noexcept {
    return natpy_try_cast<T>(p) != nullptr;
}

// A cast the checker already proved (a narrowed read); the same O(1) lookup, never null for a proven object.
template <class T, class U>
inline T* natpy_unchecked_cast(U* p) noexcept {
    return natpy_try_cast<T>(p);
}

// Whether the object's class is exactly `T` (a variance view answers for its target).
template <class T, class U>
inline bool natpy_exact_is(U* p) noexcept {
    object* o = p != nullptr ? ti_detail::as_object(p) : nullptr;
    while (o != nullptr) {
        const TypeInfo* ti = o->__natpy_ti__();
        if (ti->id == natpy_type_id_v<T>) return true;
        if ((ti->flags.load(std::memory_order_relaxed) & NATPY_TI_VIEW) == 0) return false;
        object* next = o->__natpy_view_target__();
        o = next != o ? next : nullptr;
    }
    return false;
}

// The object's concrete TypeInfo, looking through variance views.
inline const TypeInfo* natpy_exact_type_info(object* o) noexcept {
    while (o != nullptr) {
        const TypeInfo* ti = o->__natpy_ti__();
        if ((ti->flags.load(std::memory_order_relaxed) & NATPY_TI_VIEW) == 0) return ti;
        object* next = o->__natpy_view_target__();
        if (next == o) return ti;
        o = next;
    }
    return nullptr;
}

// `isinstance(o, t)` for a class known only through its TypeInfo.
inline void* natpy_try_cast_dynamic(object* o, const TypeInfo* target) noexcept {
    for (int pass = 0; o != nullptr && pass < 8; ++pass) {
        const TypeInfo* ti = o->__natpy_ti__();
        bool settled = false;
        if (void* hit = ti_detail::lookup_dynamic(o, ti, target, settled)) return hit;
        // A view publishes nothing and answers through its target (the VIEW bit is constant).
        if (settled && (ti->flags.load(std::memory_order_relaxed) & NATPY_TI_VIEW) == 0) return nullptr;
        o = ti_detail::retry_target(o, ti);
    }
    return nullptr;
}

// Whether the class `sub` describes is `super`'s class or derives from it: ids only, so neither needs binding.
inline bool natpy_type_derives(const TypeInfo* sub, const TypeInfo* super) noexcept {
    if (sub->id == super->id) return true;
    if (super->stateless()) return ti_detail::find_secondary(sub, super->id, sub->secondary_slots) != nullptr;
    size_t d = super->depth();
    return d < sub->n_display && sub->chain_ids[d] == super->id;
}

namespace ti_detail {
inline object* retry_target(object* o, const TypeInfo* ti) noexcept {
    uint32_t f = ti->flags.load(std::memory_order_acquire);
    if ((f & NATPY_TI_VIEW) != 0) {
        object* next = o->__natpy_view_target__();
        return next != o ? next : nullptr;
    }
    // Unbound: bind, then look again. Bound already (another thread finished binding after this thread's loads):
    // the acquire above orders the next lookup after the published data, which settles it.
    if ((f & NATPY_TI_UNBOUND) != 0) o->__natpy_ti__(NATPY_TI_OP_BIND);
    return o;
}
}  // namespace ti_detail

[[noreturn]] inline void natpy_throw_invalid_cast(const object* actual, const char* target) {
    const TypeInfo* ti = natpy_exact_type_info(const_cast<object*>(actual));
    natpy_throw_value_error(std::string("Invalid cast from ") + (ti != nullptr ? ti->qualname : "None") + " to " +
                            target);
}

// `object` itself: the root of every primary chain.
inline const TypeInfo* object::__natpy_ti__(unsigned op, NatpyDynTarget* dyn) const noexcept {
    if (op & NATPY_TI_OP_DESTROY) {
        natpy_rt_destroy(const_cast<object*>(this));
        return nullptr;
    }
    if (op & NATPY_TI_OP_BIND) natpy_bind_type<object>(const_cast<object*>(this));
    if (dyn != nullptr) ti_detail::set_dyn_target<object>(const_cast<object*>(this), *dyn);
    return natpy_type_info<object>();
}

// `object`'s dispatch through the most-derived class's NatpyDynOps (a variance view's forwards to its target).
inline Ref<type> object::__class__() {
    NatpyDynTarget t;
    __natpy_ti__(NATPY_TI_OP_NONE, &t);
    return natpy_self_ref(t.ops->cls(t.self));
}
inline std::string object::natpy_dynamic_repr_utf8() {
    NatpyDynTarget t;
    __natpy_ti__(NATPY_TI_OP_NONE, &t);
    return t.ops->repr(t.self);
}
inline std::string object::natpy_dynamic_str_utf8() {
    NatpyDynTarget t;
    __natpy_ti__(NATPY_TI_OP_NONE, &t);
    return t.ops->str(t.self);
}
inline std::string object::natpy_dynamic_format_utf8(std::string_view spec) {
    NatpyDynTarget t;
    __natpy_ti__(NATPY_TI_OP_NONE, &t);
    return t.ops->format(t.self, spec);
}
// `self == other` by the class of `self` alone: 0 or 1, -1 when its `==` takes no such operand.
inline int natpy_eq_answer_of(object* self, object* other) {
    NatpyDynTarget t;
    self->__natpy_ti__(NATPY_TI_OP_NONE, &t);
    return t.ops->eq(t.self, other);
}
inline bool object::natpy_dynamic_eq(object* other) { return natpy_eq_answer_of(this, other) > 0; }
inline bool natpy_object_equals_none(object* o) {
    NatpyDynTarget t;
    o->__natpy_ti__(NATPY_TI_OP_NONE, &t);
    return t.ops->eq_takes_none && t.ops->eq(t.self, nullptr) > 0;
}
// Python's `lhs == rhs` of two objects, either of them null for None: the right one is asked where the left one has no
// answer, unless it could only repeat it.
inline bool natpy_objects_eq(object* lhs, object* rhs) {
    if (lhs == rhs) return true;
    if (lhs == nullptr || rhs == nullptr) return natpy_object_equals_none(lhs != nullptr ? lhs : rhs);
    NatpyDynTarget l;
    lhs->__natpy_ti__(NATPY_TI_OP_NONE, &l);
    if (!l.ops->eq_is_identity) {
        if (const int answer = l.ops->eq(l.self, rhs); answer >= 0) return answer != 0;
    }
    NatpyDynTarget r;
    rhs->__natpy_ti__(NATPY_TI_OP_NONE, &r);
    return r.ops != l.ops && !r.ops->eq_is_identity && r.ops->eq(r.self, lhs) > 0;
}
// Whether an item of a sequence that is read in place equals `other`, either of them null for None: 0 or 1, or -1 when
// answering runs code that may change the sequence, so that the item has to be held first.
inline int natpy_unheld_eq(object* item, object* other) {
    if (item == other) return 1;
    NatpyDynTarget t;
    if (item == nullptr || other == nullptr) {
        (item != nullptr ? item : other)->__natpy_ti__(NATPY_TI_OP_NONE, &t);
        return t.ops->eq_takes_none ? -1 : 0;
    }
    NatpyDynTarget o;
    item->__natpy_ti__(NATPY_TI_OP_NONE, &t);
    other->__natpy_ti__(NATPY_TI_OP_NONE, &o);
    if (t.ops->eq_is_builtin && o.ops->eq_is_builtin) return t.ops->eq(t.self, other) > 0;
    const auto runs_none = [](const NatpyDynOps& ops) { return ops.eq_is_identity || ops.eq_is_builtin; };
    return runs_none(*t.ops) && runs_none(*o.ops) ? 0 : -1;
}
// The comparison dunder `op` of `o`'s own class: 0 or 1, -1 when it declares none that takes `other`.
inline int natpy_own_compare(object* o, object* other, unsigned op) {
    if (o == nullptr) return -1;
    NatpyDynTarget t;
    o->__natpy_ti__(NATPY_TI_OP_NONE, &t);
    return t.ops->compare != nullptr ? t.ops->compare(t.self, other, op) : -1;
}
// Whether `rhs`'s class properly derives from `lhs`'s: Python then asks it first.
inline bool natpy_right_class_derives(object* lhs, object* rhs) {
    const TypeInfo* const l = lhs->__natpy_ti__();
    const TypeInfo* const r = rhs->__natpy_ti__();
    return l != r && l->id != r->id && natpy_type_derives(r, l);
}
// `rhs`'s dunder `op` where Python asks the right operand first: its class derives from the left one's.
inline int natpy_right_first_compare(object* lhs, object* rhs, unsigned op) {
    if (lhs == nullptr || rhs == nullptr) return -1;
    return natpy_right_class_derives(lhs, rhs) ? natpy_own_compare(rhs, lhs, op) : -1;
}

inline bool object::natpy_dynamic_truthy() {
    NatpyDynTarget t;
    __natpy_ti__(NATPY_TI_OP_NONE, &t);
    return t.ops->truthy == nullptr || t.ops->truthy(t.self);
}
inline NatpyItems object::natpy_dynamic_items(NatpyItemSink& sink) {
    NatpyDynTarget t;
    __natpy_ti__(NATPY_TI_OP_NONE, &t);
    return t.ops->items != nullptr ? t.ops->items(t.self, sink) : NatpyItems::None;
}
inline size_t object::natpy_dynamic_hash() {
    NatpyDynTarget t;
    __natpy_ti__(NATPY_TI_OP_NONE, &t);
    return t.ops->hash(t.self);
}

}  // namespace rt
}  // namespace NatPy
