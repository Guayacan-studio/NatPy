#pragma once

#include <concepts>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <optional>
#include <string>
#include <type_traits>
#include <utility>

#include "export.h"

// Selects NatPy's memory-model backend. Default: SGCL, a concurrent
// mark-and-sweep collector (detail/object_gc.h) that supports cyclic
// references. `--no-gc` at the natpy CLI (threaded through by the driver as
// -DNATPY_RT_NO_GC on the backend compile) selects the original intrusive
// atomic-refcounting backend (detail/object_refcount.h) instead, for
// destruction with the last handle, at the cost of leaking local ownership cycles.
//
// Both backends expose the exact same public surface -- object, Ref<T>,
// NullableRef<T>, natpy_make_ref, natpy_downcast_ref, Boxed<T>/box, None -- so codegen
// (src/codegen/*) emits identical C++ text regardless of which is selected.
// See docs/01-type-system/memory-model.md for the full write-up of both.
#if defined(NATPY_RT_NO_GC)
#include "detail/object_refcount.h"
#else
#include "detail/object_gc.h"
#endif

// NTI: needs the backend's object/Ref/NullableRef (runtime-type-info.md).
#include "type_info.h"

namespace NatPy {
namespace rt {

// Null-safe wrapper around `object::__natpy_view_target__()` (generic-variance.md §6
// "Transparency"): `is` codegen (emit_source.cpp) and the tuple paths of
// natpy_cast_object/natpy_object_holds unwrap a variance view before comparing or
// testing, but an operand's raw pointer can be null there -- e.g. `x is y` for two
// `T | None`-typed locals that are `None` at runtime. Calling the virtual through a null
// pointer is undefined behavior, so a null pointer passes straight through.
inline object* natpy_view_target_or_null(object* p) { return p != nullptr ? p->__natpy_view_target__() : p; }

class type;

/// Return the builtin `type` singleton. Used to avoid the recurrency: type of type of type ..., just __type.
/// Defined once, by the `builtins` owner (detail/state_impl.h), like every class descriptor whose identity is
/// observable (shared-libraries.md I2).
NATPY_RT_API NatPy::rt::Ref<type> __type();

// The builtin `type` class. Every NatPy reference type inherits this virtually.
// Every object's `__class__()` returns one of these (NatpyDynOps, type_info.h).
// `__name__`/`__module__` are always compile-time string-literal constants
// (every constructor call below passes a narrow literal), so a
// non-owning `string_view` is safe for the descriptor's whole lifetime.
// `x` of a type parameter that may stand for a handle or a value type, as what `->` reaches a member through.
template <typename T>
decltype(auto) natpy_member_access(const T& x) {
    if constexpr (requires { x.operator->(); }) return (x);
    else return std::addressof(x);
}

class type : virtual public NatPy::rt::object {
public:
    NATPY_RT_TYPE_INFO(type)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("builtins.type");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "type";
    std::string_view __name__;
    std::string_view __module__;
    // The class this descriptor stands for, as NTI sees its instances (a value type's are its boxes): the target of
    // `isinstance(x, t)` for a run-time `t` (runtime-type-info.md §5). Null for `NoneType`.
    const TypeInfo* natpy_described = nullptr;
    type(std::string_view name, std::string_view module) : __name__(name), __module__(module) {}
    type(std::string_view name, std::string_view module, const TypeInfo* described)
        : __name__(name), __module__(module), natpy_described(described) {}
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
    static NatPy::rt::Ref<NatPy::rt::type> s__class__() { return NatPy::rt::__type(); }
};

// The class object of a generic class instantiation or an interface whose descriptor would carry nothing but its
// identity (classes-inheritance.md §7): one class for all of them, so a translation unit using `Box[int]` instantiates
// no descriptor of its own. A descriptor that keeps members derives from it where its class derives from such a class.
class generic_type : public virtual type {
public:
    NATPY_RT_TYPE_INFO(generic_type)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("builtins.generic_type");
    static constexpr bool natpy_primary = false;  // a base of stateful and stateless classes' descriptors alike
    using natpy_bases = natpy_type_list<type>;
    static constexpr const char* natpy_qualname = "type";
    generic_type(std::string_view name, std::string_view module, const TypeInfo* described)
        : type(name, module, described) {}
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner

protected:
    // Only as a base: the most-derived descriptor initializes the virtual `type` itself.
    generic_type() : type({}, {}) {}
};

// The process-wide class object of the erased class `described` (`name`/`module` are its public ones), made on the
// first request and cached in `described` (runtime-type-info.md §7). Defined by the `builtins` owner.
NATPY_RT_API Ref<generic_type> natpy_generic_class_of(const TypeInfo* described, const char* name,
                                                      const char* module) noexcept;

// `isinstance(p, t)` for a class known only at run time: `t` a descriptor, `p` an object (null is no instance).
template <class U>
bool natpy_isinstance_type(const type* t, U* p) noexcept {
    if (t == nullptr || t->natpy_described == nullptr || p == nullptr) return false;
    object* o = const_cast<object*>(static_cast<const object*>(p));
    if (natpy_try_cast_dynamic(o, t->natpy_described) != nullptr) return true;
    // A boxed `bool` is an `int`; the boxes themselves are unrelated classes.
    return t->natpy_described->id == natpy_type_id_v<int64_t> && natpy_exact_type_info(o)->id == natpy_type_id_v<bool>;
}

// The same for an unboxed value of value type `V`: `t` is `object`, `V` itself, a value base of `V` (whose descriptor
// `V`'s own derives, as the value types derive), or `int` for a `bool`.
template <class V>
bool natpy_isinstance_type_value(const type* t) {
    if (t == nullptr || t->natpy_described == nullptr) return false;
    const uint64_t target = t->natpy_described->id;
    if (target == object::natpy_type_id || target == natpy_type_id_v<V>) return true;
    if constexpr (std::is_same_v<V, bool>) {
        return target == natpy_type_id_v<int64_t>;
    } else if constexpr (requires { V::s__class__(); }) {
        return natpy_try_cast_dynamic(V::s__class__().operator->(), t->__natpy_ti__()) != nullptr;
    } else {
        return false;
    }
}

// `issubclass(a, b)` for two classes known at run time (runtime-type-info.md §5a): an id-only ancestry test on the
// TypeInfos they describe. A value type's descriptor describes its box, which has no value bases, so a value type's
// own ancestry is its descriptor's: the descriptors chain as the value types do. `NoneType` describes nothing.
inline bool natpy_issubclass(const type* a, const type* b) noexcept {
    if (a == nullptr || b == nullptr) return false;
    const TypeInfo* sub = a->natpy_described;
    const TypeInfo* super = b->natpy_described;
    if (super == nullptr) return sub == nullptr;
    if (super->id == object::natpy_type_id) return true;
    if (sub == nullptr) return false;
    if (natpy_type_derives(sub, super)) return true;
    const bool sub_box = (sub->flags.load(std::memory_order_relaxed) & NATPY_TI_BOX) != 0;
    const bool super_box = (super->flags.load(std::memory_order_relaxed) & NATPY_TI_BOX) != 0;
    if (!sub_box || !super_box) return false;
    if (sub->id == natpy_type_id_v<bool>) return super->id == natpy_type_id_v<int64_t>;
    // A primitive's descriptor is a plain `type`, which says nothing about the primitive's ancestry.
    const TypeInfo* sub_cls = a->__natpy_ti__();
    const TypeInfo* super_cls = b->__natpy_ti__();
    if (sub_cls->id == type::natpy_type_id || super_cls->id == type::natpy_type_id) return false;
    return natpy_type_derives(sub_cls, super_cls);
}

// The class of a primitive value (`type(1)`,`type(x).__name__`): one singleton per primitive, so
// `type(1) is type(2)`. Defined by the `builtins` owner.
NATPY_RT_API NatPy::rt::Ref<type> natpy_int_class();
NATPY_RT_API NatPy::rt::Ref<type> natpy_float_class();
NATPY_RT_API NatPy::rt::Ref<type> natpy_bool_class();
NATPY_RT_API NatPy::rt::Ref<type> natpy_tuple_class();  // a fixed tuple's
NATPY_RT_API NatPy::rt::Ref<type> natpy_none_class();

// A `def f[T](t: type[T])` takes its `t` as `Ref<D>` with `D` the class's nested descriptor `C::type_npy7`; this
// recovers the storage type of the class's instances (`Ref<C>`, or a value type's own struct), which each
// descriptor class names as `natpy_instance` (emit_header.cpp's emit_type_descriptor). `generic_type` names none: a
// call passing an erased generic's class spells `T` explicitly.
template <typename D>
using type_instance_t = typename D::natpy_instance;

// Marker base for every compiled `enum.Enum` class's nested `type`
// descriptor -- lets a runtime check recognize "this is some Enum" without
// inspecting the enum's underlying `Value` representation
// (value-vs-reference.md §7).
//
// Each marker declares its own default constructor: `type` carries
// `__name__`/`__module__` and so has no default constructor of its own, and a
// class with a virtual base must be able to initialize that base or its own
// default constructor is deleted outright (independently of how it is
// actually used). The placeholder identity passed here is never observed --
// C++ lets only the most-derived class initialize a virtual base, and that is
// always a generated `<Class>::type`, which initializes `NatPy::rt::type`
// directly with the enum's real name/module (emit_header.cpp's
// emit_type_descriptor).
class EnumType : public virtual type {
public:
    NATPY_RT_TYPE_INFO(EnumType)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("enum.EnumType");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "type";
    using natpy_bases = natpy_type_list<type>;
    EnumType() : type("Enum", "enum") {}
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
};

// Marker bases for `IntEnum`/`StrEnum`: their nested `type` descriptor
// derives from these instead of the bare `EnumType`. NatPy's IntEnum/StrEnum
// values stay flat structs -- they do not physically inherit from int64_t or
// builtins::str -- so `isinstance(x, int)`/`isinstance(x, str)` against a
// boxed enum value is resolved via `natpy_isa<IntEnumType>`/
// `natpy_isa<StrEnumType>` on the value's type descriptor rather than
// falling out of the object's own layout (value-vs-reference.md §7,
// "IntEnum/StrEnum and isinstance").
class IntEnumType : public virtual EnumType {
public:
    NATPY_RT_TYPE_INFO(IntEnumType)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("enum.IntEnumType");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "type";
    using natpy_bases = natpy_type_list<EnumType>;
    IntEnumType() : type("IntEnum", "enum") {}
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
};
class StrEnumType : public virtual EnumType {
public:
    NATPY_RT_TYPE_INFO(StrEnumType)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("enum.StrEnumType");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "type";
    using natpy_bases = natpy_type_list<EnumType>;
    StrEnumType() : type("StrEnum", "enum") {}
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
};

// The compile-time counterpart of the three marker descriptors above. They
// answer "is this boxed object an IntEnum?" at runtime, through the value's
// type descriptor; this answers "may this type argument bind an
// `IntEnum`-annotated parameter?" at compile time, for the implicit
// enum-kind-bounded type parameter a bare `Enum`/`IntEnum`/`StrEnum`
// parameter annotation desugars to (value-vs-reference.md §7).
//
// Keyed on a `static constexpr` tag emitted into every enum struct
// (emit_header.cpp's emit_enum_struct) rather than on the nested `type`
// descriptor: that descriptor is emitted out-of-line precisely because it
// holds complete-type members, so a concept naming it would be ill-formed at
// the point these constraints are checked. A `static constexpr` member is
// complete as soon as the enum struct itself is.
//
// `IsAnyEnum` is the `Enum` bound and admits IntEnum/StrEnum too, matching
// CPython's own subclass relation.
enum class EnumTag : int { Plain = 0, Int = 1, Str = 2 };

template <class T>
concept IsAnyEnum = requires {
    { T::__natpy_enum_tag } -> std::convertible_to<EnumTag>;
};

// `module.ClassName` for a class descriptor, dotted the way CPython spells a
// type inside a default repr. The module qualifier is omitted for `builtins`,
// matching CPython (`repr(object())` is `<object object at 0x...>`, not
// `<builtins.object object at 0x...>`). Shared by
// `object::natpy_default_repr_utf8` below and by repr.h's matching
// `@value_type` fallback, which reaches its descriptor through the static
// `s__class__()` -- a value type has no vtable to hold a virtual
// `__class__()`.
inline std::string natpy_qualified_type_name(const Ref<type>& cls) {
    std::string out;
    if (cls->__module__ != "builtins") {
        out += std::string(cls->__module__);
        out += '.';
    }
    out += std::string(cls->__name__);
    return out;
}

// `object`'s default runtime repr/str (declared in detail/object_gc.h /
// detail/object_refcount.h -- see there for why this dispatch point exists at
// all): CPython's own `object.__repr__` shape,
// `<module.ClassName object at 0x...>`. Defined here rather than at the
// declaration because it reads the identity fields off `__class__()`, which
// needs `type` complete.
//
// The address is genuinely this instance's, formatted the way CPython's `%p`
// renders it -- lowercase hex with an `0x` prefix -- so it is inherently
// process-specific and can never match a differential CPython run verbatim,
// only modulo the address. `natpy_default_str_utf8` falls through to repr,
// exactly as CPython's `object.__str__` delegates to `object.__repr__`.
inline std::string object::natpy_default_repr_utf8() {
    char addr[32];
    std::snprintf(addr, sizeof(addr), "0x%llx",
                  static_cast<unsigned long long>(reinterpret_cast<std::uintptr_t>(this)));
    std::string out = "<";
    out += natpy_qualified_type_name(__class__());
    out += " object at ";
    out += addr;
    out += '>';
    return out;
}

// Comparison overloads for mixed NullableRef<T> and Ref<T> operands, plus
// both-sides-NullableRef<T> (needed e.g. by a dataclass's auto-generated
// `__eq__` comparing a `SomeInterface | None` field).
template <typename T>
bool operator==(const NullableRef<T>& lhs, const Ref<T>& rhs) {
    if (lhs.is_none()) return false;
    return lhs.unwrap() == rhs;
}
template <typename T>
bool operator==(const Ref<T>& lhs, const NullableRef<T>& rhs) {
    return !rhs.is_none() && lhs == rhs.unwrap_unchecked();
}
template <typename T>
bool operator==(const NullableRef<T>& lhs, const NullableRef<T>& rhs) {
    if (lhs.is_none() || rhs.is_none()) return lhs.is_none() && rhs.is_none();
    return lhs.unwrap() == rhs.unwrap();
}
template <typename T>
bool operator!=(const NullableRef<T>& lhs, const Ref<T>& rhs) {
    return lhs.is_none() || lhs.unwrap_unchecked() != rhs;
}
template <typename T>
bool operator!=(const Ref<T>& lhs, const NullableRef<T>& rhs) {
    return rhs.is_none() || lhs != rhs.unwrap_unchecked();
}
template <typename T>
bool operator!=(const NullableRef<T>& lhs, const NullableRef<T>& rhs) {
    if (lhs.is_none() || rhs.is_none()) return lhs.is_none() != rhs.is_none();
    return lhs.unwrap_unchecked() != rhs.unwrap_unchecked();
}

// Different element types (an `object | None` against a `str`): compared as
// `object`, which dispatches to the runtime type's own equality.
template <typename T, typename U>
    requires(!std::is_same_v<T, U>) && std::is_base_of_v<object, T> && std::is_base_of_v<object, U>
bool operator==(const NullableRef<T>& lhs, const Ref<U>& rhs) {
    if (lhs.is_none() || !rhs) return false;
    object* a = lhs.unwrap().operator->();
    object* b = rhs.operator->();
    return a == b || a->natpy_dynamic_eq(b);
}
template <typename T, typename U>
    requires(!std::is_same_v<T, U>) && std::is_base_of_v<object, T> && std::is_base_of_v<object, U>
bool operator==(const Ref<U>& lhs, const NullableRef<T>& rhs) {
    return rhs == lhs;
}
template <typename T, typename U>
    requires(!std::is_same_v<T, U>) && std::is_base_of_v<object, T> && std::is_base_of_v<object, U>
bool operator!=(const NullableRef<T>& lhs, const Ref<U>& rhs) {
    return !(lhs == rhs);
}
template <typename T, typename U>
    requires(!std::is_same_v<T, U>) && std::is_base_of_v<object, T> && std::is_base_of_v<object, U>
bool operator!=(const Ref<U>& lhs, const NullableRef<T>& rhs) {
    return !(lhs == rhs);
}

// Traits distinguishing reference handles (plain and nullable) from value
// types, used both by natpy_to_object's value-overload guard and by the generic
// cast helper natpy_cast_object (exceptions.h). Match the Ref<U>/
// NullableRef<U> templates themselves rather than probing for element_type,
// which would also match unrelated std types (e.g. std::unique_ptr<T>).
template <typename T> struct is_ref : std::false_type {};
template <typename U> struct is_ref<Ref<U>> : std::true_type {};
template <typename T> struct is_nullable_ref : std::false_type {};
template <typename U> struct is_nullable_ref<NullableRef<U>> : std::true_type {};
template <typename T> struct is_std_optional : std::false_type {};
template <typename U> struct is_std_optional<std::optional<U>> : std::true_type {};

// `Nullable<T>` -- the storage of a `T | None` slot whose `T` is a still-generic
// type parameter (generics.md §7). Idempotent by construction, so a nullable
// type argument substituted into a nullable slot collapses to one layer, which
// is what Python's own type algebra says (`Optional[Optional[X]]` *is*
// `Optional[X]`). Each specialization names exactly the storage the concrete
// category already uses, so a generic signature and a concrete one agree on the
// ABI with no bridging helper at the call site.
template <typename T> struct nullable_of { using type = std::optional<T>; };
template <typename U> struct nullable_of<Ref<U>> { using type = NullableRef<U>; };
template <typename U> struct nullable_of<NullableRef<U>> { using type = NullableRef<U>; };
template <typename U> struct nullable_of<std::optional<U>> { using type = std::optional<U>; };
template <typename T> using Nullable = typename nullable_of<T>::type;

// `x is None` over any storage a type parameter can substitute to. The
// non-nullable overload is what makes `T | None` and a non-nullable `T`
// instantiation of the same template both compile; it folds to `false` at -O0.
template <typename T>
constexpr bool natpy_is_none(const T&) noexcept {
    return requires { typename T::natpy_none_value; };  // `builtins._NoneType`, None as a type argument's value
}
template <typename U>
constexpr bool natpy_is_none(const std::optional<U>& v) noexcept {
    return !v.has_value() || natpy_is_none(*v);
}
template <typename U>
bool natpy_is_none(const NullableRef<U>& v) noexcept { return v.is_none(); }

// Narrowing natpy_unwrap (nullability.md §4): the checker has already proven the
// value non-null, so none of these overloads re-check. The non-nullable
// overload keeps a generic body compiling for a `T` that never was nullable.
template <typename U>
constexpr const U& natpy_unwrap(const std::optional<U>& v) noexcept { return *v; }
template <typename U>
Ref<U> natpy_unwrap(const NullableRef<U>& v) noexcept { return v.unwrap_unchecked(); }
template <typename U>
Ref<U> natpy_unwrap(NullableRef<U>&& v) noexcept { return std::move(v).unwrap_unchecked(); }
template <typename T>
constexpr const T& natpy_unwrap(const T& v) noexcept { return v; }

// `(name := value)` when the same statement also reads `name` somewhere else (control-flow.md §5, "Walrus and
// evaluation order"): the previous value moves into `old`, a temporary that lives until the end of the
// full-expression, so whatever was evaluated from it before the walrus ran (the `this` of `name.m(name := v)`,
// a borrowed `T*` argument, the base of `name.a.m(...)`) stays alive at least as long as CPython keeps it. The
// old value is released when the full-expression ends instead of at the assignment: no extra retain or release.
template <typename H, typename V>
H& natpy_walrus_rebind(H& target, V&& value, std::optional<H>&& old = std::nullopt) {
    if constexpr (std::is_same_v<std::remove_cvref_t<V>, H>) {
        if (std::addressof(value) == std::addressof(target)) return target;  // `(x := x)`, a nested walrus
    }
    // A value read out of the old pointee (`x := x.next`) stays valid after the move: `old` holds the pointee.
    old.emplace(std::move(target));
    target = std::forward<V>(value);
    return target;
}

// A prvalue copy of `v`: `natpy_copy(f)(f := g)` calls the function `f` held before its arguments ran.
template <typename T>
std::remove_cvref_t<T> natpy_copy(const T& v) {
    return v;
}

// `del v`: lets go of what the local `v` holds. Nothing reads `v` until it is assigned again.
template <typename T>
void natpy_release(T& v) {
    [[maybe_unused]] T released(std::move(v));
}

// `natpy_to_object(v)` -- the uniform "unify a Python value into an `object`
// reference". Four overloads:
//   - a value type:      call natpy_box(v)            -> Ref<object>
//   - an optional value: box what it holds            -> NullableRef<object>, None null
//   - a Ref<U> handle:   upcast to Ref<object>  -> identity, no allocation
//   - a NullableRef<U>:  upcast preserving nullness -> NullableRef<object>
template <typename T, typename = std::enable_if_t<!is_ref<T>::value && !is_nullable_ref<T>::value>>
Ref<object> natpy_to_object(const T& v) {
    return natpy_box(v);
}
template <typename U>
NullableRef<object> natpy_to_object(const std::optional<U>& v) {
    return v.has_value() ? NullableRef<object>(natpy_box(*v)) : NullableRef<object>();
}
template <typename U>
Ref<object> natpy_to_object(const Ref<U>& v) {
    return Ref<object>(v);
}
template <typename U>
NullableRef<object> natpy_to_object(const NullableRef<U>& v) {
    return NullableRef<object>(v);
}

[[noreturn]] void natpy_raise_none_as_object();  // exceptions.h

// What a generic body's value becomes in an `object` or an `object | None` slot when its type parameter stands for a
// nullable type (generics.md §7): the slot asks for its own handle, and only the first refuses None.
struct NatpyNullableObject {
    NullableRef<object> value;
    operator NullableRef<object>() const { return value; }
    operator Ref<object>() const {
        if (value.is_none()) [[unlikely]] natpy_raise_none_as_object();
        return value.unwrap();
    }
};
template <typename T>
auto natpy_param_to_object(const T& v) {
    auto handle = natpy_to_object(v);
    if constexpr (is_nullable_ref<decltype(handle)>::value) {
        return NatpyNullableObject{std::move(handle)};
    } else {
        return handle;
    }
}

// `reversed(obj)` fallback for a class declaring `__getitem__` + `__len__`
// but not `__reversed__` (dunder-methods.md's reversed() protocol; emitted
// from emit_source.cpp's `reversed(...)` codegen): eager reversal via
// indexing. `src[i]` resolves uniformly for both a value-type receiver (its
// `__getitem__` renames to a real member `operator[]`) and a `Ref<T>`
// receiver (forwards through `Ref<T>`'s own generic templated `operator[]`,
// detail/object_gc.h / object_refcount.h) -- only the `__len__()` dispatch
// differs between the two (`.` vs `->`), hence the `IsValue` switch.
//
// Deliberately a genuine (non-lambda) function template, not inlined at the
// call site as a C++ immediately-invoked lambda: confirmed on real MSVC
// hardware that declaring a `Ref<T>` local (or even just a same-typed
// parameter, with no method call on it at all) inside a lambda body is
// rejected by that toolchain's parser for a nested-namespace template
// instantiation like `Ref<NatPy::builtins::list<int64_t>>`, while the
// identical declaration at ordinary function scope compiles cleanly.
template <typename ListT, bool IsValue, typename SrcT>
Ref<ListT> natpy_reversed_fallback(SrcT src) {
    auto out = natpy_make_ref<ListT>();
    int64_t n;
    if constexpr (IsValue) {
        n = static_cast<int64_t>(src.__len__());
    } else {
        n = static_cast<int64_t>(src->__len__());
    }
    for (int64_t i = n - 1; i >= 0; --i) {
        out->append(src[i]);
    }
    return out;
}

// A `Ref<Derived>` reaches a `NullableRef<Base>` through `Ref<Base>`: two user conversions in one step.
template <typename T, typename U>
constexpr bool natpy_upcasts_into_nullable() {
    if constexpr (is_nullable_ref<T>::value && is_ref<U>::value) {
        return std::is_convertible_v<const U&, std::remove_cvref_t<decltype(std::declval<const T&>().unwrap())>>;
    } else {
        return false;
    }
}

// One element of a fixed tuple converted to a `tuple[T, ...]`'s element type:
// a value into an `object` slot is boxed, anything else converts directly.
template <typename T, typename Arg>
T natpy_convert_elem(Arg&& v) {
    using U = std::remove_cvref_t<Arg>;
    if constexpr (std::is_same_v<U, std::nullptr_t>) {
        return T();  // a `None` literal: the (necessarily nullable) slot's own None
    } else if constexpr (variance_detail::is_function_case_v<T, U>) {
        return natpy_variance_convert<T>(v);  // one `Callable` as another, keeping the function it is
    } else if constexpr (std::is_convertible_v<Arg&&, T>) {
        return T(std::forward<Arg>(v));
    } else if constexpr (natpy_upcasts_into_nullable<T, U>()) {
        return T(std::remove_cvref_t<decltype(std::declval<const T&>().unwrap())>(std::forward<Arg>(v)));
    } else if constexpr (is_ref<U>::value) {
        return T(Ref<object>(v));  // a reference into an `object`/`object | None` slot: upcast, never box
    } else if constexpr (is_nullable_ref<U>::value) {
        return v.is_none() ? T() : natpy_convert_elem<T>(v.unwrap());
    } else if constexpr (is_std_optional<U>::value) {
        return v.has_value() ? natpy_convert_elem<T>(v.value()) : T();  // a nullable value: None or the value
    } else if constexpr (natpy_is_std_tuple_v<T> && natpy_is_std_tuple_v<U>) {
        return [&]<size_t... I>(std::index_sequence<I...>) {
            return T(natpy_convert_elem<std::tuple_element_t<I, T>>(std::get<I>(v))...);
        }(std::make_index_sequence<std::tuple_size_v<T>>{});
    } else {
        return T(natpy_box(v));
    }
}

// One item of a builtin container, into `sink` (NatpyItemSink).
template <typename T>
void natpy_put_item(NatpyItemSink& sink, const T& v) {
    if constexpr (std::is_same_v<T, bool>) {
        sink.natpy_put(v);
    } else if constexpr (std::is_floating_point_v<T>) {
        sink.natpy_put(static_cast<double>(v));
    } else if constexpr (std::is_integral_v<T>) {
        sink.natpy_put(static_cast<int64_t>(v));
    } else if constexpr (natpy_is_std_tuple_v<T>) {
        sink.natpy_put_tuple(
            [](NatpyItemSink& to, const void* tuple) { natpy_put_tuple_items(to, *static_cast<const T*>(tuple)); }, &v);
    } else if constexpr (is_std_optional<T>::value) {
        if (v.has_value()) natpy_put_item(sink, *v);
        else sink.natpy_put(NullableRef<object>());
    } else {
        sink.natpy_put(NullableRef<object>(natpy_to_object(v)));
    }
}
template <typename... Ts>
void natpy_put_tuple_items(NatpyItemSink& sink, const std::tuple<Ts...>& v) {
    std::apply([&](const auto&... item) { (natpy_put_item(sink, item), ...); }, v);
}

// A `None` literal bound to a still-generic `T` slot: converts to whichever
// nullable storage `T` turns out to be (`std::optional<U>` or `NullableRef<U>`).
struct natpy_none_t {
    // Not for `builtins._NoneType`, which takes a None as its value.
    template <typename U>
        requires(!requires { typename U::natpy_none_value; })
    operator std::optional<U>() const { return std::nullopt; }
    template <typename U>
    operator NullableRef<U>() const { return NullableRef<U>(); }
};
inline constexpr natpy_none_t natpy_none{};

// A type whose every value is None: the literal's two spellings and `builtins._NoneType`, None as a type argument's value.
template <typename T>
inline constexpr bool natpy_is_none_value_v =
    std::is_same_v<T, std::nullptr_t> || std::is_same_v<T, natpy_none_t> || requires { typename T::natpy_none_value; };

// A present value for whatever `std::optional` the slot turns out to be (a nullable `Callable` parameter whose
// type names a receiver's type parameter): converts to `std::optional<U>` holding `U(value)`.
template <typename F>
struct natpy_some_t {
    F value;
    template <typename U>
    operator std::optional<U>() const {
        return std::optional<U>(U(value));
    }
};
template <typename F>
natpy_some_t<std::decay_t<F>> natpy_some(F&& value) {
    return {std::forward<F>(value)};
}

// A `-> None` callable adapted to return `R{}` after running: `builtins._NoneType` for a generic slot whose result
// type parameter it binds (generics.md §7a), or `natpy_none_t` for a `Callable[..., T | None]` slot, which converts
// to the slot's nullable result (nullability.md §4).
template <typename R, typename F>
struct NatpyReturning {
    F f;
    template <typename... A>
        requires std::is_invocable_v<const F&, A...>
    R operator()(A&&... args) const {
        f(std::forward<A>(args)...);
        return R{};
    }
    // Still the callable it runs (operators-dunders.md §9).
    NatpyCallableIdentity natpy_identity() const noexcept {
        if constexpr (std::is_pointer_v<F>) return natpy_function_identity(f);
        else if constexpr (requires { f.natpy_identity(); }) return f.natpy_identity();
        else return {};
    }
};
template <typename R, typename F>
NatpyReturning<R, F> natpy_returning(F f) {
    return {std::move(f)};
}

// One element of a container display built up statement by statement (a PEP
// 448 unpacking display, collections.md §10), direct-list-initialized into the
// container's element type so a narrowing conversion stays the compile error an
// ordinary display's `std::initializer_list<T>{...}` element gives. The one
// numeric promotion the checker licenses (`int`/`bool` into a `float` slot,
// display_retargeting) is an explicit conversion.
template <typename T, typename U>
T natpy_display_elem(U&& v) {
    if constexpr (std::is_floating_point_v<T> && std::is_integral_v<std::remove_cvref_t<U>>) {
        return static_cast<T>(v);
    } else {
        return T{std::forward<U>(v)};
    }
}

// What an ordinary class `C` of module `module` defines once, in its module's .cpp: its TypeInfo, its descriptor, and the
// key functions that anchor both vtables there (shared-libraries.md I3).
#define NATPY_RT_CLASS_DEFINE(C, name, module)                                                                       \
    NATPY_RT_TYPE_INFO_DEFINE(C)                                                                                     \
    NATPY_RT_TYPE_INFO_DEFINE(C::type_npy7)                                                                          \
    void C::__natpy_key_function__() {}                                                                              \
    void C::type_npy7::__natpy_key_function__() {}                                                                   \
    C::type_npy7::type_npy7() : ::NatPy::rt::type(name, module, ::NatPy::rt::natpy_type_info<C>()) {}                \
    ::NatPy::rt::Ref<C::type_npy7> C::s__class__() {                                                                 \
        /* natpy-state: expanded in the .cpp of the module that owns C, so one per process */                         \
        static auto i = ::NatPy::rt::natpy_make_ref<type_npy7>();                                                    \
        return i;                                                                                                    \
    }

} // namespace rt
} // namespace NatPy

