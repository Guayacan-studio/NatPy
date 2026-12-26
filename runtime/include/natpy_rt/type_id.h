#pragma once

// NatPy Type Info (NTI) identities: compile-time 64-bit type ids and the vocabulary every class declares for its
// TypeInfo (docs/01-type-system/runtime-type-info.md §2). Included by both memory-model backends ahead of `object`;
// the TypeInfo itself and the casts live in type_info.h.

#include <concepts>
#include <cstdint>
#include <string_view>
#include <type_traits>

namespace NatPy {
namespace rt {

struct TypeInfo;
class object;
struct NatpyDynOps;

// What a class declares in `natpy_redefined_below`: the dunders that only a subclass may know (classes-inheritance.md
// §5e), so that a test or comparison of objects typed as the class has to ask the object's own class.
enum : unsigned {
    NATPY_BELOW_TRUTH = 1,
    NATPY_BELOW_EQ = 2,
    NATPY_BELOW_NE = 4,
    NATPY_BELOW_LT = 8,
    NATPY_BELOW_LE = 16,
    NATPY_BELOW_GT = 32,
    NATPY_BELOW_GE = 64,
    NATPY_BELOW_ANY = 127,
};
template <class T>
consteval unsigned natpy_below() {
    if constexpr (requires { T::natpy_redefined_below; }) return T::natpy_redefined_below;
    else return 0;
}
// What `__natpy_ti__` does besides returning the class's TypeInfo (runtime-type-info.md §3).
enum NatpyTiOp : unsigned {
    NATPY_TI_OP_NONE = 0,
    NATPY_TI_OP_BIND = 1,     // bind the class's deltas from this complete object first
    NATPY_TI_OP_DESTROY = 2,  // --no-gc: destroy the object (its last reference is gone) and return null
};
// Destroys a complete `D` the refcounted backend allocated (detail/object_refcount.h); a no-op under SGCL, which
// destroys an object through its own allocation metadata.
template <class D>
void natpy_rt_destroy(D* d) noexcept;
// The complete object and its class's NatpyDynOps (type_info.h), which `__natpy_ti__` reports on request.
struct NatpyDynTarget {
    void* self = nullptr;
    const NatpyDynOps* ops = nullptr;
};

// The direct bases a class lists for its TypeInfo, in its C++ base-clause order.
template <class... Ts>
struct natpy_type_list {};

// murmur3's fmix64: spreads every input bit into the low 6 bits a secondary-table slot uses.
constexpr uint64_t natpy_type_fmix(uint64_t k) noexcept {
    k ^= k >> 33;
    k *= 0xff51afd7ed558ccdULL;
    k ^= k >> 33;
    k *= 0xc4ceb9fe1a85ec53ULL;
    k ^= k >> 33;
    return k;
}

// 0 is reserved: an unbound display entry holds it, so no real id may.
constexpr uint64_t natpy_type_nonzero(uint64_t h) noexcept { return h != 0 ? h : 0x9e3779b97f4a7c15ULL; }

// The id of a non-generic class, from its dotted `module.Qualname` (FNV-1a, then fmix64).
constexpr uint64_t natpy_type_hash(std::string_view qualified) noexcept {
    uint64_t h = 0xcbf29ce484222325ULL;
    for (char c : qualified) {
        h ^= static_cast<unsigned char>(c);
        h *= 0x100000001b3ULL;
    }
    return natpy_type_nonzero(natpy_type_fmix(h));
}

// The id of a generic instantiation (or any composite type) from its origin id and its arguments' ids, in order.
constexpr uint64_t natpy_type_mix(uint64_t origin) noexcept { return origin; }
template <class... Rest>
constexpr uint64_t natpy_type_mix(uint64_t origin, uint64_t arg, Rest... rest) noexcept {
    uint64_t h = natpy_type_fmix(origin ^ (arg + 0x9e3779b97f4a7c15ULL + (origin << 6) + (origin >> 2)));
    return natpy_type_mix(natpy_type_nonzero(h), static_cast<uint64_t>(rest)...);
}

// TypeInfo::flags (type_info.h); here so a class body can name its kind bits.
inline constexpr uint32_t NATPY_TI_UNBOUND = 1u << 0;    // deltas not recorded yet: every lookup misses
inline constexpr uint32_t NATPY_TI_BINDING = 1u << 1;    // a thread is recording them
inline constexpr uint32_t NATPY_TI_STATELESS = 1u << 2;  // a secondary-table type (target kind)
inline constexpr uint32_t NATPY_TI_VIEW = 1u << 3;       // a variance view: a miss retries on its target
inline constexpr uint32_t NATPY_TI_TUPLE = 1u << 4;      // a boxed tuple shape
inline constexpr uint32_t NATPY_TI_BOX = 1u << 5;        // a `Boxed<V>`: the class a value type's descriptor describes
inline constexpr uint32_t NATPY_TI_KIND_MASK = ~(NATPY_TI_UNBOUND | NATPY_TI_BINDING);

// ---- The id of every C++ type a NatPy type argument maps to (composites: type_info.h) ---------------------------

template <class T>
inline constexpr bool natpy_ti_dependent_false = false;

template <class T>
struct natpy_type_id_trait {
    static_assert(natpy_ti_dependent_false<T>, "NatPy: no NTI type id for this C++ type (type_info.h)");
};
template <class T>
    requires requires {
        { T::natpy_type_id } -> std::convertible_to<uint64_t>;
        typename T::natpy_type_self;
    }
struct natpy_type_id_trait<T> {
    // Static members are inherited: a class that declares no identity of its own would silently answer as its base.
    static_assert(std::is_same_v<typename T::natpy_type_self, T>,
                  "NatPy: this class declares no NTI identity of its own (natpy_type_self/natpy_type_id)");
    static constexpr uint64_t value = T::natpy_type_id;
};
// A generic class declares a dependent id as a function, evaluated only once its arguments are complete (§2).
template <class T>
    requires requires {
        { T::natpy_type_id() } -> std::convertible_to<uint64_t>;
        typename T::natpy_type_self;
    }
struct natpy_type_id_trait<T> {
    static_assert(std::is_same_v<typename T::natpy_type_self, T>,
                  "NatPy: this class declares no NTI identity of its own (natpy_type_self/natpy_type_id)");
    static constexpr uint64_t value = T::natpy_type_id();
};
// The fundamental C++ types: `int`/`float`/`bool` are the ones `int64_t`/`double`/`bool` spell; every other one (a
// `cython.*` primitive, primitives.md) keeps its own C++ name, so two distinct C++ types never share an id.
template <class T>
constexpr std::string_view natpy_fundamental_type_name() noexcept {
    if constexpr (std::is_same_v<T, int64_t>) return "builtins.int";
    else if constexpr (std::is_same_v<T, double>) return "builtins.float";
    else if constexpr (std::is_same_v<T, bool>) return "builtins.bool";
    else if constexpr (std::is_same_v<T, void>) return "c.void";
    else if constexpr (std::is_same_v<T, char>) return "c.char";
    else if constexpr (std::is_same_v<T, signed char>) return "c.signed_char";
    else if constexpr (std::is_same_v<T, unsigned char>) return "c.unsigned_char";
    else if constexpr (std::is_same_v<T, short>) return "c.short";
    else if constexpr (std::is_same_v<T, unsigned short>) return "c.unsigned_short";
    else if constexpr (std::is_same_v<T, int>) return "c.int";
    else if constexpr (std::is_same_v<T, unsigned>) return "c.unsigned";
    else if constexpr (std::is_same_v<T, long>) return "c.long";
    else if constexpr (std::is_same_v<T, unsigned long>) return "c.unsigned_long";
    else if constexpr (std::is_same_v<T, long long>) return "c.long_long";
    else if constexpr (std::is_same_v<T, unsigned long long>) return "c.unsigned_long_long";
    else if constexpr (std::is_same_v<T, float>) return "c.float";
    else if constexpr (std::is_same_v<T, long double>) return "c.long_double";
    else if constexpr (std::is_same_v<T, wchar_t>) return "c.wchar_t";
    else if constexpr (std::is_same_v<T, char8_t>) return "c.char8_t";
    else if constexpr (std::is_same_v<T, char16_t>) return "c.char16_t";
    else if constexpr (std::is_same_v<T, char32_t>) return "c.char32_t";
    else return {};
}
template <class T>
    requires(std::is_fundamental_v<T> && !std::is_same_v<T, std::nullptr_t>)
struct natpy_type_id_trait<T> {
    static_assert(!natpy_fundamental_type_name<T>().empty(), "NatPy: no NTI type id for this fundamental type");
    static constexpr uint64_t value = natpy_type_hash(natpy_fundamental_type_name<T>());
};
template <class T>
struct natpy_type_id_trait<T*> {
    static constexpr uint64_t value =
        natpy_type_mix(natpy_type_hash("c.pointer"), natpy_type_id_trait<std::remove_cv_t<T>>::value);
};
template <class T>
inline constexpr uint64_t natpy_type_id_v = natpy_type_id_trait<std::remove_cvref_t<T>>::value;

template <class D>
inline TypeInfo* natpy_type_info() noexcept;
namespace ti_detail {
template <class D>
void set_dyn_target(D* d, NatpyDynTarget& out) noexcept;
}
template <class D>
void natpy_bind_type(D* d) noexcept;

// `p`'s `T` subobject when the object is a `T`, else null (type_info.h); declared here for the backends' casts.
template <class T, class U>
inline T* natpy_try_cast(U* p) noexcept;

// A class's Python name, for messages. Folded at compile time: a dllimport'ed `@__instantiate__` class reads its
// members through the import table, and MSVC exports no inline static data member of a dllexport instantiation.
template <class T>
constexpr const char* natpy_ti_name() noexcept {
    if constexpr (requires { T::natpy_qualname; }) {
        constexpr const char* name = T::natpy_qualname;
        return name;
    } else {
        return "<unnamed>";
    }
}

// Raises the ValueError of a failed checked downcast, naming the object's class and the target (type_info.h).
[[noreturn]] inline void natpy_throw_invalid_cast(const object* actual, const char* target);

// What every class declares in its body: its own identity marker (NATPY_RT_TYPE_SELF), and, when it can be
// instantiated, the accessor overrides (NATPY_RT_TYPE_INFO, which includes the marker).
#define NATPY_RT_TYPE_SELF(D) using natpy_type_self = D;
// The accessor's body; `D` is complete where it expands, and it names every template a class's TypeInfo needs.
#define NATPY_RT_TYPE_INFO_BODY(D)                                                                            if (op & ::NatPy::rt::NATPY_TI_OP_DESTROY) {                                                                  ::NatPy::rt::natpy_rt_destroy(const_cast<D*>(this));                                                      return nullptr;                                                                                       }                                                                                                         if (op & ::NatPy::rt::NATPY_TI_OP_BIND) ::NatPy::rt::natpy_bind_type<D>(const_cast<D*>(this));           if (dyn != nullptr) ::NatPy::rt::ti_detail::set_dyn_target<D>(const_cast<D*>(this), *dyn);               return ::NatPy::rt::natpy_type_info<D>();
#define NATPY_RT_TYPE_INFO(D)                                                                                 NATPY_RT_TYPE_SELF(D)                                                                                     using natpy_ti_owner = D;                                                                                 const ::NatPy::rt::TypeInfo* __natpy_ti__(unsigned op = ::NatPy::rt::NATPY_TI_OP_NONE,                                                             ::NatPy::rt::NatpyDynTarget* dyn = nullptr) const noexcept override {         NATPY_RT_TYPE_INFO_BODY(D)                                                                            }
// A non-template class's `__natpy_ti__` is declared in its body (the emitter adds the declaration, with the library's
// export attribute) and defined by NATPY_RT_TYPE_INFO_DEFINE in the module's .cpp: a translation unit that only
// includes the header then instantiates none of the class's TypeInfo templates (runtime-type-info.md §3).
#define NATPY_RT_TYPE_INFO_OWNED(D) NATPY_RT_TYPE_SELF(D) using natpy_ti_owner = D;
// The same for a class of the runtime, whose NATPY_RT_TYPE_INFO_DEFINE is in the `builtins` owner (detail/state_impl.h).
// Its first out-of-line virtual, so it anchors the class's vtable there (shared-libraries.md, "Key functions").
#define NATPY_RT_TYPE_INFO_OF_OWNER(D)                                                                                \
    NATPY_RT_TYPE_INFO_OWNED(D)                                                                                       \
    NATPY_RT_API const ::NatPy::rt::TypeInfo* __natpy_ti__(unsigned op = ::NatPy::rt::NATPY_TI_OP_NONE,               \
                                                           ::NatPy::rt::NatpyDynTarget* dyn = nullptr) const noexcept override;
#define NATPY_RT_TYPE_INFO_DEFINE(D)                                                                           const ::NatPy::rt::TypeInfo* D::__natpy_ti__(unsigned op, ::NatPy::rt::NatpyDynTarget* dyn) const noexcept {         NATPY_RT_TYPE_INFO_BODY(D)                                                                            }

}  // namespace rt
}  // namespace NatPy
