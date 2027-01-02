#pragma once

#include <cstdint>
#include <stdexcept>
#include <functional>
#include <string>
#include <tuple>
#include <string_view>
#include <vector>
#include <type_traits>
#include <utility>

#include "../export.h"
#include "exception_fwd.h"
#include "late_init.h"
#include "../type_id.h"
#include "sgcl_external.h"

namespace NatPy {
namespace rt {

struct NatpyPercentArg;


// The default backend: SGCL (github.com/pebal/sgcl), a concurrent
// mark-and-sweep collector. Selected by object.h unless NATPY_RT_NO_GC is
// defined; see that file and docs/01-type-system/memory-model.md for the
// rationale (this resolves the long-open cyclic-reference question -- SGCL
// collects local ownership cycles that intrusive refcounting cannot).
//
// This header exposes the exact same public surface as
// detail/object_refcount.h -- object, Ref<T>, NullableRef<T>, natpy_make_ref,
// natpy_downcast_ref, Boxed<T>/box, None -- so codegen (src/codegen/*) emits
// identical C++ text regardless of which backend is selected. Only the
// *internal* representation differs: Ref<T> wraps an sgcl::tracked_ptr<T>
// instead of a raw T* with manual retain()/release(); natpy_make_ref/box go
// through sgcl::make_tracked instead of `new`; natpy_downcast_ref re-tracks the
// NTI-cast pointer (natpy_self_ref) instead of retain().
//
// One consequence worth flagging here (documented in full in memory-model.md
// section on `--no-gc`): destructors under this backend run on SGCL's
// background collector thread at a non-deterministic time, not synchronously
// with the release of the last handle.

class object; // Forward declaration -- natpy_downcast_ref/natpy_downcast_nullable_ref below name
              // `object*` (the __natpy_view_target__() unwrap target) ahead of the full
              // class definition further down this file.

template <typename T>
class NullableRef; // Forward declaration.

template <typename T>
class Ref; // Forward declaration so natpy_downcast_ref can be friended below.

template <typename Derived, typename Base>
Ref<Derived> natpy_downcast_ref(const Ref<Base>& src);

// Forward declaration so natpy_self_ref can be friended below -- see its
// definition after the Ref<T> class for the full rationale.
template <typename T>
Ref<T> natpy_self_ref(T* self);

template <typename T>
class Ref {
private:
    sgcl::tracked_ptr<T> ptr_;

    template <typename U> friend class Ref;
    template <typename U> friend class NullableRef;
    template <typename D, typename B> friend Ref<D> natpy_downcast_ref(const Ref<B>&);
    template <typename U> friend Ref<U> natpy_self_ref(U*);

    // Tag type so the tracked_ptr-wrapping constructor below can't be
    // reached through implicit conversion (sgcl::unique_ptr<U> converts
    // implicitly to *both* sgcl::unique_ptr<T> and sgcl::tracked_ptr<T>,
    // which would otherwise make e.g. natpy_box()'s
    // `Ref<object>(sgcl::make_tracked<Boxed<T>>(v))` ambiguous against the
    // public sgcl::unique_ptr<T>&& constructor below).
    struct TrackedTag {};

    // Internal: wrap an existing tracked_ptr, e.g. a re-tracked pointer
    // (natpy_self_ref, natpy_downcast_ref) or a NullableRef<T> already
    // known to be non-null (NullableRef::unwrap). Unlike the refcounted
    // backend's `explicit Ref(T* ptr)`, SGCL objects have no independent
    // raw-pointer "adoption" story -- every Ref<T> is built either from a
    // sgcl::unique_ptr<T> (natpy_make_ref/box, via the public constructor below)
    // or from an already-tracked pointer via this private constructor.
    // Still enforces the non-null invariant so `Ref<T>` can never silently
    // hold null regardless of which internal path constructed it.
    NATPY_RT_FORCE_INLINE Ref(sgcl::tracked_ptr<T> p, TrackedTag) : ptr_(std::move(p)) {
        if (!ptr_) natpy_throw_value_error("Compile-time safety breach: Assigned Null to Ref.");
    }

public:
    // Public alias naming the pointee type, so generic helpers (e.g. the
    // NatPy::rt::natpy_cast_object<Ref<U>> helper in object.h) can recover
    // the element type from a Ref<U> template argument. Mirrored by the
    // refcounted backend (detail/object_refcount.h).
    using element_type = T;

    // The public construction path: wraps what sgcl::make_tracked returns.
    NATPY_RT_FORCE_INLINE Ref(sgcl::unique_ptr<T>&& u) noexcept : ptr_(std::move(u)) {}

    Ref() = delete;
    Ref(std::nullptr_t) = delete;
    Ref& operator=(std::nullptr_t) = delete;

    // The one hole in the non-null invariant, and the reason it stays a
    // tag-gated constructor no ordinary conversion can reach: a class field
    // whose `__init__` assignment can't be lowered into the C++ member-
    // initializer list is constructed empty here and assigned in the
    // constructor body instead (detail/late_init.h,
    // docs/01-type-system/classes-inheritance.md). Reading such a field
    // before its assigning statement runs dereferences null -- a hard crash,
    // never a garbage value.
    NATPY_RT_FORCE_INLINE explicit Ref(LateInit) noexcept {}

    NATPY_RT_FORCE_INLINE ~Ref() = default;

    // tracked_ptr's own copy/move already do the right thing (a single
    // atomic store, no manual retain/release bookkeeping needed). The
    // --no-gc companion hand-writes the matching move-assignment operator
    // (detail/object_refcount.h) so `a = std::move(b);` is zero-traffic on
    // both backends (docs/04-compiler-internals/refcount-elision.md).
    NATPY_RT_FORCE_INLINE Ref(const Ref& other) noexcept = default;
    NATPY_RT_FORCE_INLINE Ref(Ref&& other) noexcept = default;
    NATPY_RT_FORCE_INLINE Ref& operator=(const Ref& other) noexcept = default;
    NATPY_RT_FORCE_INLINE Ref& operator=(Ref&& other) noexcept = default;

    // Upcasting converting constructor (e.g., Ref<A> to Ref<IBase>,
    // Ref<Derived> to Ref<Base>), mirroring the refcounted backend's.
    template <typename U,
              typename = std::enable_if_t<std::is_convertible_v<U*, T*>>>
    NATPY_RT_FORCE_INLINE Ref(const Ref<U>& other) noexcept : ptr_(other.ptr_) {}

    template <typename U,
              typename = std::enable_if_t<std::is_convertible_v<U*, T*>>>
    NATPY_RT_FORCE_INLINE Ref(Ref<U>&& other) noexcept : ptr_(std::move(other.ptr_)) {}

    NATPY_RT_FORCE_INLINE T* operator->() const noexcept { return ptr_.get(); }
    NATPY_RT_FORCE_INLINE T* get() const noexcept { return ptr_.get(); }
    NATPY_RT_FORCE_INLINE T& operator*()  const noexcept { return *ptr_; }
    NATPY_RT_FORCE_INLINE explicit operator bool() const noexcept { return static_cast<bool>(ptr_); }

    // Generic read-only subscript (operators-dunders.md §6): forwards
    // whatever argument shape T::__getitem__ itself declares (a plain
    // int64_t, a std::tuple<...> for multi-dim subscripting, ...) -- unlike
    // every other overloadable operator, C++ requires operator[] to be a
    // non-static member, so there is no free-function-glue path the way
    // __add__/__eq__/etc. get; this member, generic across every T via the
    // `requires` clause below, is the only way `ref_obj[i]` read syntax can
    // exist at all for a reference type. Deliberately NOT paired with a
    // mutable/assignable overload: __setitem__ is an independent method
    // that need not be "assign through what __getitem__ returned" the way
    // a value type's flat storage naturally supports, so `ref_obj[i] = v`
    // stays on its own direct `__setitem__(i, v)` lowering (emit_source.cpp)
    // rather than routing through a proxy-reference object -- unifying
    // reads alone here doesn't need one.
    template <typename... Args>
        requires requires(T& t, Args&&... args) { t.__getitem__(std::forward<Args>(args)...); }
    auto operator[](Args&&... args) const {
        if (!ptr_) natpy_throw_null_pointer_exception("subscript on None");
        return ptr_->__getitem__(std::forward<Args>(args)...);
    }
};

// Simple factory helper emitted by the compiler.
template <typename T, typename... Args>
Ref<T> natpy_make_ref(Args&&... args) {
    // An instance's `__natpy_ti__` must be its own class's: one inherited from a base would answer, and bind
    // deltas, as that base (runtime-type-info.md §3).
    if constexpr (std::is_base_of_v<object, T>) {
        static_assert(std::is_same_v<typename T::natpy_ti_owner, T>,
                      "NatPy: an instantiated class must declare NATPY_RT_TYPE_INFO itself");
    }
    return Ref<T>(sgcl::make_tracked<T>(std::forward<Args>(args)...));
}

// Python construction, which is two steps: allocate the object in its empty
// state (the compiler-generated trivial constructor) and then run the
// translated `__init__` body on it -- classes-inheritance.md §4a. One
// expression, so a construction still nests wherever an expression can (a
// call argument, a comprehension element, a `natpy_raise(...)` operand).
//
// `r->__init__(...)` binds statically, matching Python's own qualified
// `Base.__init__(self, ...)` dispatch; when `T` declares no `__init__` of its
// own, ordinary name lookup finds the inherited one. If `__init__` throws,
// `r` is a fully-formed handle to a partially-initialized object and unwinds
// like any other local.
template <typename T, typename... Args>
Ref<T> natpy_make_init(Args&&... args) {
    Ref<T> r = natpy_make_ref<T>();
    r->__init__(std::forward<Args>(args)...);
    return r;
}

// Called by a module with a `@value_type` that has a `__del__`; only --no-gc (detail/object_refcount.h) has a use for it.
inline void natpy_declares_value_finalizer() noexcept {}

// The --no-gc companion counts handles (detail/object_refcount.h); a traced heap cannot tell, so contents are copied.
template <typename T>
bool natpy_sole_handle(const Ref<T>&) noexcept {
    return false;
}
template <typename T>
class NullableRef;
template <typename T>
bool natpy_sole_handle(const NullableRef<T>&) noexcept {
    return false;
}

// Adopts a raw `T*` that is already a live, GC-tracked object (i.e. `self`
// inside an ordinary method body) into a brand-new Ref<T> aliasing the same
// object. Emitted by codegen wherever a bare `self`/`cls` name is used as a
// first-class value (e.g. `return self`) rather than merely as the receiver
// of a method call or field access (those still lower to a bare `this`,
// unchanged). Unlike the refcounted backend, SGCL needs no manual retain
// step -- sgcl::tracked_ptr<T>'s raw-pointer constructor re-tracks an
// already-live object directly. The TrackedTag overload wraps the result,
// the same private-constructor path natpy_downcast_ref uses.
template <typename T>
Ref<T> natpy_self_ref(T* self) {
    // SGCL's adoption constructor (third_party/sgcl/SPEC.md §3.3): valid for a live object, including one whose
    // constructor is still running (`self` escaping from a constructor) -- a store of it is not an ownership handover.
    return Ref<T>(sgcl::tracked_ptr<T>(self), typename Ref<T>::TrackedTag{});
}

// Reconstructs an owning Ref<T> from a *borrowed*, non-owning `T*` at a
// boundary that needs an owning handle -- see the --no-gc companion in
// detail/object_refcount.h for the full rationale. Under SGCL this is
// exactly natpy_self_ref: re-track an already-live pointer, no counter op.
template <typename T>
Ref<T> natpy_borrow_to_owned(T* borrowed) {
    return natpy_self_ref(borrowed);
}

// Downcasts a Ref<Base> to Ref<Derived> through NTI (runtime-type-info.md §5), looking through a variance view to
// the object it shows: the narrowing a checked `isinstance` already proved, or `cast`. A mismatch is a NatPy
// ValueError. SGCL re-tracks the adjusted pointer of a live object directly (natpy_self_ref).
template <typename Derived, typename Base>
Ref<Derived> natpy_downcast_ref(const Ref<Base>& src) {
    Base* raw = src.operator->();
    Derived* p = natpy_try_cast<Derived>(raw);
    if (p == nullptr) natpy_throw_invalid_cast(raw, natpy_ti_name<Derived>());
    return natpy_self_ref<Derived>(p);
}

// Emit a universal representation for None.
constexpr std::nullptr_t None = nullptr;

template <typename T>
class NullableRef {
private:
    sgcl::tracked_ptr<T> ptr_;
    template <typename U> friend class NullableRef;
    template <typename U> friend class Ref;

public:
    NATPY_RT_FORCE_INLINE NullableRef() noexcept = default;
    // Takes `nullptr` alone: the literal 0 is a null pointer constant too, and `f(0)` must not see a None here.
    template <std::same_as<std::nullptr_t> N>
    NATPY_RT_FORCE_INLINE NullableRef(N) noexcept {}

    // Direct-initialization empty state for natpy_late_init_value<T>() -- see its
    // own comment (detail/late_init.h) for why this must be preferred over
    // the default constructor's value-initialization under the SGCL
    // backend. Same observable state (null) as NullableRef(), reached
    // without the intervening zero-init that lets a nested tracked_ptr's
    // construction be missed as an inline child pointer of the enclosing
    // object.
    NATPY_RT_FORCE_INLINE explicit NullableRef(LateInit) noexcept {}

    NATPY_RT_FORCE_INLINE NullableRef(const Ref<T>& non_null) noexcept : ptr_(non_null.ptr_) {}

    // Adopting move from an owning Ref<T> -- steals the tracked_ptr, leaves
    // the source empty. Mirrors the --no-gc companion so
    // natpy_borrow_to_nullable() and any codegen-emitted
    // `NullableRef<T>(std::move(ref))` select the same constructor on both
    // backends.
    NATPY_RT_FORCE_INLINE NullableRef(Ref<T>&& non_null) noexcept : ptr_(std::move(non_null.ptr_)) {}

    // Upcasting converting constructor (e.g. NullableRef<A> to
    // NullableRef<IBase>), null-preserving: a None stays None, a non-null
    // handle keeps its GC-tracked identity. Mirrors Ref<T>'s own upcasting
    // constructor so the uniform `natpy_to_object` cast in object.h can bring a
    // nullable handle up to `object | None` (NullableRef<object>) without
    // dropping nullness.
    template <typename U, typename = std::enable_if_t<std::is_convertible_v<U*, T*>>>
    NATPY_RT_FORCE_INLINE NullableRef(const NullableRef<U>& other) noexcept : ptr_(other.ptr_) {}

    template <typename U, typename = std::enable_if_t<std::is_convertible_v<U*, T*>>>
    NATPY_RT_FORCE_INLINE NullableRef(NullableRef<U>&& other) noexcept : ptr_(std::move(other.ptr_)) {}

    NATPY_RT_FORCE_INLINE ~NullableRef() = default;

    // tracked_ptr already has correct copy/move semantics (a single atomic
    // store) -- unlike the refcounted backend, no hand-written copy/move
    // members are needed to avoid a leak or a double-free here.
    NATPY_RT_FORCE_INLINE NullableRef(const NullableRef& other) noexcept = default;
    NATPY_RT_FORCE_INLINE NullableRef(NullableRef&& other) noexcept = default;
    NATPY_RT_FORCE_INLINE NullableRef& operator=(const NullableRef& other) noexcept = default;
    NATPY_RT_FORCE_INLINE NullableRef& operator=(NullableRef&& other) noexcept = default;

    NATPY_RT_FORCE_INLINE NullableRef& operator=(std::nullptr_t) noexcept {
        ptr_ = nullptr;
        return *this;
    }

    NATPY_RT_FORCE_INLINE NullableRef& operator=(const Ref<T>& non_null) noexcept {
        ptr_ = non_null.ptr_;
        return *this;
    }

    NATPY_RT_FORCE_INLINE NullableRef& operator=(Ref<T>&& non_null) noexcept {
        ptr_ = std::move(non_null.ptr_);
        return *this;
    }

    Ref<T> unwrap() const& {
        if (!ptr_) natpy_throw_null_pointer_exception("Attempted to unwrap None.");
        return Ref<T>(ptr_, typename Ref<T>::TrackedTag{});
    }

    NATPY_RT_FORCE_INLINE Ref<T> unwrap() && {
        if (!ptr_) natpy_throw_null_pointer_exception("Attempted to unwrap None.");
        return Ref<T>(std::move(ptr_), typename Ref<T>::TrackedTag{});
    }

    // Unchecked companion of unwrap(), for a use the compiler's own
    // control-flow narrowing (nullability.md §4) has already proven non-null.
    NATPY_RT_FORCE_INLINE Ref<T> unwrap_unchecked() const& noexcept {
        return Ref<T>(ptr_, typename Ref<T>::TrackedTag{});
    }
    NATPY_RT_FORCE_INLINE Ref<T> unwrap_unchecked() && noexcept {
        return Ref<T>(std::move(ptr_), typename Ref<T>::TrackedTag{});
    }

    // Borrowing dereference (refcount-elision.md, Phase 5): the checked, non-owning companion of unwrap() for
    // a use that only dereferences the handle (`x.natpy_deref()->m()`). Same null check, same cold throw and
    // message as unwrap(), but the result is the raw pointee -- no retain, no release (and, on the GC backend,
    // no tracked_ptr copy). Sound only where the handle itself provably outlives the use (a frame-bound local no
    // callee can rebind); codegen emits it solely where the analysis proved that.
    NATPY_RT_FORCE_INLINE T* natpy_deref() const {
        if (!ptr_) natpy_throw_null_pointer_exception("Attempted to unwrap None.");
        return ptr_.get();
    }

    NATPY_RT_FORCE_INLINE bool is_none() const noexcept { return !ptr_; }
    NATPY_RT_FORCE_INLINE explicit operator bool() const noexcept { return static_cast<bool>(ptr_); }

    NATPY_RT_FORCE_INLINE T* operator->() const noexcept { return ptr_.get(); }
    NATPY_RT_FORCE_INLINE T* get() const noexcept { return ptr_.get(); }
};

// Nullable companion of natpy_borrow_to_owned -- see detail/object_refcount.h.
template <typename T>
NullableRef<T> natpy_borrow_to_nullable(T* borrowed) {
    if (borrowed == nullptr) return NullableRef<T>();
    return NullableRef<T>(natpy_self_ref(borrowed));  // NullableRef(Ref&&) steals
}

// Nullable-source companion of natpy_downcast_ref: an `isinstance(x, Derived)` narrowing of a `Base | None` operand
// with no preceding `is not None` check. A null source is a mismatch too.
template <typename Derived, typename Base>
Ref<Derived> natpy_downcast_nullable_ref(const NullableRef<Base>& src) {
    Base* raw = src.operator->();
    Derived* p = natpy_try_cast<Derived>(raw);
    if (p == nullptr) natpy_throw_invalid_cast(raw, natpy_ti_name<Derived>());
    return natpy_self_ref<Derived>(p);
}

class type;

// Receives a tuple's items as `object | None`, for isinstance()/cast() against a `tuple[...]` of
// an `object`-typed value (a boxed fixed tuple, or the `tuple[T, ...]` it was boxed as).
struct NatpyTupleVisitor {
    virtual ~NatpyTupleVisitor() = default;
    virtual void natpy_tuple_size(size_t n) = 0;
    virtual void natpy_tuple_item(const NullableRef<object>& item) = 0;
};
// What natpy_put_items put: a mapping puts each key and then its value. `Other` is a mapping of the user's own.
enum class NatpyItems : unsigned char { None, Sequence, Mapping, OrderedMapping, OtherMapping, Set };
// Receives a builtin container's items (natpy_put_item), a number or a tuple as it is: boxing it here would compile a
// box of every element type wherever a container of it is.
struct NatpyItemSink {
    virtual ~NatpyItemSink() = default;
    virtual void natpy_put(int64_t v) = 0;
    virtual void natpy_put(double v) = 0;
    virtual void natpy_put(bool v) = 0;
    virtual void natpy_put(const NullableRef<object>& v) = 0;
    // `feed(sink, tuple)` puts the items of a fixed tuple into `sink`.
    virtual void natpy_put_tuple(void (*feed)(NatpyItemSink& sink, const void* tuple), const void* tuple) = 0;
};

// Unlike the refcounted backend, SGCL does not require a common base for its own
// bookkeeping -- this exists purely so NatPy's own upcast conversions
// (Ref<Derived> -> Ref<Base>, Ref<T> -> Ref<object>) and NTI's type tests
// and downcasts have a polymorphic root to convert through, matching the
// refcounted backend's `object` contract.
class object {
public:
    object() = default;
    // Not virtual: an object is destroyed as its complete class, by SGCL's allocation metadata or, under --no-gc,
    // through `__natpy_ti__(NATPY_TI_OP_DESTROY)` -- a virtual destructor would cost every class its own thunks.
    ~object() = default;
    // The key function (shared-libraries.md I3): defined by the `builtins` owner, so this class's vtable and typeinfo
    // are strong in that image rather than a weak copy in every image.
    NATPY_RT_API virtual void __natpy_key_function__();

    // Disable copying and moving to enforce strict pointer-based lifecycles
    // (same contract as the refcounted backend, even though SGCL itself
    // does not require it).
    object(const object&) = delete;
    object& operator=(const object&) = delete;

    // The topmost `__del__` class's once-only guard initializer (`bool natpy_del_done_ = this->natpy_arm_finalizer()`):
    // SGCL finds the class's `natpy_finalize()` from its own metadata, so there is nothing to arm here. The
    // refcounted backend marks the object as finalizable (detail/object_refcount.h).
    bool natpy_arm_finalizer() noexcept { return false; }

    // The class's TypeInfo; `op` may first bind its deltas from this complete object or (--no-gc) destroy it, and `dyn`
    // receives the complete object with its class's NatpyDynOps (runtime-type-info.md §3, §3a). One virtual for all of it,
    // since each override of a virtual-base member costs a virtual thunk per class.
    virtual const TypeInfo* __natpy_ti__(unsigned op = NATPY_TI_OP_NONE, NatpyDynTarget* dyn = nullptr) const noexcept;
    using natpy_type_self = object;
    using natpy_ti_owner = object;
    static constexpr uint64_t natpy_type_id = natpy_type_hash("builtins.object");
    static constexpr bool natpy_primary = true;  // the root of every primary chain
    static constexpr const char* natpy_qualname = "object";

    NATPY_RT_API static NatPy::rt::Ref<type> s__class__();  // defined by the `builtins` owner
    // The object's class, and its `repr`/`str`/`format`/`==`/`hash` when the operand's static type is `object` (or an
    // ancestor declaring no such dunder): dispatched through the most-derived class's NatpyDynOps (type_info.h)
    // rather than virtuals, since `object` is a virtual base and each override of one of its virtuals
    // costs a virtual thunk in every class. `std::string`, not `builtins::str`, so nothing here needs the stdlib.
    NatPy::rt::Ref<NatPy::rt::type> __class__();
    std::string natpy_dynamic_repr_utf8();
    std::string natpy_dynamic_str_utf8();
    std::string natpy_dynamic_format_utf8(std::string_view spec);
    bool natpy_dynamic_eq(object* other);
    bool natpy_dynamic_truthy();
    // Puts the items of a builtin list, tuple or dict (a key, then its value) into `sink`, and says which it is.
    NatpyItems natpy_dynamic_items(NatpyItemSink& sink);
    size_t natpy_dynamic_hash();
    // `isinstance(x, tuple)` at runtime: a boxed fixed tuple or a `tuple[T, ...]`.
    virtual bool natpy_is_tuple() const { return false; }
    // Feeds this tuple's items to `v`; false when this is no tuple.
    virtual bool natpy_tuple_visit(NatpyTupleVisitor&) { return false; }
    // `object`'s own behavior (CPython's `object.__repr__` & co.), for a class with no dunder of its own.
    std::string natpy_default_repr_utf8();
    std::string natpy_default_str_utf8() { return natpy_default_repr_utf8(); }
    std::string natpy_default_format_utf8(std::string_view spec);
    bool natpy_default_eq(object* other) { return this == other; }
    size_t natpy_default_hash() { return std::hash<const void*>()(static_cast<const void*>(this)); }
    // `fmt % self` for an `object`-typed value: a boxed tuple's items / a str-keyed dict's lookup.
    virtual bool natpy_dynamic_percent_tuple(std::vector<NatpyPercentArg>& out);
    virtual bool natpy_dynamic_percent_mapping(const std::string& key, NatpyPercentArg& out);
    // A bytes-like value's raw payload, for a `%b`/`%s` operand of a bytes `%`; false for anything else.
    virtual bool natpy_dynamic_bytes_payload(std::string&) const { return false; }

    // Unwraps one hop of a synthesized `G__variance_view` (generic-
    // variance.md §6): a view overrides this to forward to its own wrapped
    // `__inner`'s target, so `is`/`isinstance`/dunder dispatch can see
    // straight through an arbitrary chain of views to the real underlying
    // object (the "views are fully transparent" decision). The default --
    // every ordinary, non-view object -- is itself: unwrapping a non-view
    // is a no-op, so callers can apply this unconditionally without first
    // checking whether the operand is a view at all.
    virtual object* __natpy_view_target__() { return this; }
};

// Formats a boxed value for `Boxed<T>`'s repr/str overrides below. Declared
// here, defined in repr.h: the formatting machinery lives there and depends
// on this header, so the definition cannot precede `Boxed<T>`. Both calls
// below are dependent expressions, so they resolve at `Boxed<T>`'s point of
// instantiation -- by which point repr.h (pulled in by the natpy.h umbrella
// every generated translation unit includes) has been seen in full.
template <typename T>
inline constexpr bool natpy_is_std_tuple_v = false;
template <typename... Ts>
inline constexpr bool natpy_is_std_tuple_v<std::tuple<Ts...>> = true;

template <typename T>
std::string natpy_boxed_repr_utf8(const T& v);
template <typename T>
std::string natpy_boxed_str_utf8(const T& v);
template <typename T>
std::string natpy_boxed_format_utf8(const T& v, std::string_view spec);
template <typename T>
int natpy_boxed_eq(const T& v, object* other);
template <typename T>
size_t natpy_boxed_hash(const T& v);
template <typename T>
bool natpy_boxed_truthy(const T& v);
template <typename... Ts>
void natpy_put_tuple_items(NatpyItemSink& sink, const std::tuple<Ts...>& v);
template <typename T>
bool natpy_boxed_percent_tuple(const T& v, std::vector<NatpyPercentArg>& out);

// Defined in object.h: one element converted to a slot type (boxing into `object`).
template <typename T, typename Arg>
T natpy_convert_elem(Arg&& v);

// A boxed primitive's class, declared again in object.h and defined by the `builtins` owner.
NATPY_RT_API Ref<type> natpy_int_class();
NATPY_RT_API Ref<type> natpy_float_class();
NATPY_RT_API Ref<type> natpy_bool_class();
NATPY_RT_API Ref<type> natpy_tuple_class();

// Reference-type wrapper around any value type T. Inherits `object`, so a
// Ref<Boxed<T>> is assignable to Ref<object>.
template <typename T>
class Boxed : public object {
public:
    // NTI: a box answers type tests as the Python type it holds (`isinstance(o, int)` is `Boxed<int64_t>`'s id).
    NATPY_RT_TYPE_INFO(Boxed)
    static constexpr uint64_t natpy_type_id = natpy_type_id_v<T>;
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "Boxed";
    static constexpr uint32_t natpy_type_flags = NATPY_TI_BOX;
    T value;

    explicit Boxed(T v) : value(std::move(v)) {}

    // A boxed value reports the *boxed type's* own class descriptor, not
    // `object`'s: a runtime type query against an erased `Ref<object>`
    // (`type(x)`, or the `isinstance(x, int)`/`(x, str)` marker-base downcast
    // that recognizes a boxed IntEnum/StrEnum member -- value-vs-reference.md
    // §7) has nothing else to go on, since a value type contributes no vtable
    // of its own to the box. `T` is a primitive (`int64_t`, `double`, `bool`)
    // for most boxes, which has no descriptor at all -- those keep `object`'s.
    using natpy_own_dyn = Boxed;  // its own NatpyDynOps entries (type_info.h)
    NatPy::rt::Ref<NatPy::rt::type> natpy_own_class() {
        if constexpr (requires { T::s__class__(); }) {
            return T::s__class__();
        } else if constexpr (std::is_same_v<T, bool>) {
            return natpy_bool_class();
        } else if constexpr (std::is_same_v<T, int64_t>) {
            return natpy_int_class();
        } else if constexpr (std::is_same_v<T, double>) {
            return natpy_float_class();
        } else if constexpr (natpy_is_std_tuple_v<T>) {
            return natpy_tuple_class();
        } else {
            return object::s__class__();
        }
    }

    // Boxing must stay observationally transparent to `repr`/`str`/`print`
    // (value-vs-reference.md §6): an `object`-typed slot holding `natpy_box(42)`
    // prints `42`, not the box.
    std::string natpy_own_repr_utf8() { return natpy_boxed_repr_utf8(value); }
    std::string natpy_own_str_utf8() { return natpy_boxed_str_utf8(value); }
    std::string natpy_own_format_utf8(std::string_view spec) { return natpy_boxed_format_utf8(value, spec); }
    bool natpy_dynamic_percent_tuple(std::vector<NatpyPercentArg>& out) override {
        return natpy_boxed_percent_tuple(value, out);
    }
    int natpy_own_eq(object* other) { return natpy_boxed_eq(value, other); }
    bool natpy_own_truthy() { return natpy_boxed_truthy(value); }
    NatpyItems natpy_own_items(NatpyItemSink& sink)
        requires natpy_is_std_tuple_v<T>
    {
        natpy_put_tuple_items(sink, value);
        return NatpyItems::Sequence;
    }
    bool natpy_is_tuple() const override { return natpy_is_std_tuple_v<T>; }
    bool natpy_tuple_visit(NatpyTupleVisitor& v) override {
        if constexpr (natpy_is_std_tuple_v<T>) {
            v.natpy_tuple_size(std::tuple_size_v<T>);
            std::apply([&](const auto&... e) { (v.natpy_tuple_item(natpy_convert_elem<NullableRef<object>>(e)), ...); },
                       value);
            return true;
        } else {
            return false;
        }
    }
    size_t natpy_own_hash() { return natpy_boxed_hash(value); }
};

// SGCL destroys an object through its own allocation metadata; nothing calls this under the default backend.
template <class D>
void natpy_rt_destroy(D*) noexcept {}

// Box: wraps a value type into a fresh Ref<object>. sgcl::make_tracked
// returns sgcl::unique_ptr<Boxed<T>>, which converts implicitly to
// sgcl::unique_ptr<object> (its own upcasting constructor), binding
// Ref<object>'s sgcl::unique_ptr<T>&& constructor above.
template <typename T>
Ref<object> natpy_box(const T& v) {
    static_assert(!natpy_is_std_optional_v<T>, "NatPy: box what a `T | None` holds, never the optional (None is null)");
    return Ref<object>(sgcl::make_tracked<Boxed<T>>(v));
}

// Unbox: unwraps a Ref<object> back to T. Defined in exceptions.h (not
// here), same split rationale as the refcounted backend -- see
// detail/object_refcount.h's matching comment.


} // namespace rt
} // namespace NatPy

// `natpy_variance_convert` (generic-variance.md §6) -- shared verbatim with the
// --no-gc backend; see detail/object_refcount.h's matching comment for the
// full rationale (why this lives in its own header, and why the include
// sits after this file's own `namespace NatPy::rt` closes).
#include "variance.h"

