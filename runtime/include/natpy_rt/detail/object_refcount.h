#pragma once

#include <atomic>
#include <cstdint>
#include <optional>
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
#include "small_alloc.h"
#include "../type_id.h"

namespace NatPy {
namespace rt {

struct NatpyPercentArg;


// The --no-gc backend: intrusive atomic refcounting. Selected by object.h
// when NATPY_RT_NO_GC is defined; see that file and
// docs/01-type-system/memory-model.md for why this exists alongside the
// default SGCL-backed detail/object_gc.h. This file is otherwise unchanged
// from NatPy's original (and only, pre-SGCL) memory model.

template <typename T>
class NullableRef; // Forward declaration.

class object; // Forward declaration.

#if defined(NATPY_RT_REFCOUNT_STATS)
// Opt-in process-wide retain/release tallies (build the runtime with
// -DNATPY_RT_REFCOUNT_STATS). Used by the refcount-elision A/B benchmark to
// show `-frefcount-opt` cuts the traffic. Defined by the `builtins` owner.
NATPY_RT_API std::atomic<uint64_t>& natpy_refcount_stats_retains();
NATPY_RT_API std::atomic<uint64_t>& natpy_refcount_stats_releases();
#endif

// Refcount plumbing calls the `object` base's `retain()`/`release()`
// through these helpers rather than a bare `ptr_->retain()` /
// `ptr_->release()`: a pointee type is free to declare its own ordinary
// method named `release` (e.g. `threading.Lock.release()`), which would
// otherwise hide `object::release` at unqualified lookup and turn every
// `Ref<Lock>` destruction into a call into user code. Passing through a
// `const object*` parameter forces the calls to resolve on `object`.
namespace refcount_detail {
inline void obj_retain(const object* o) noexcept;
inline void obj_release(const object* o) noexcept;
inline void obj_retain_n(const object* o, uint32_t n) noexcept;
inline void obj_release_n(const object* o, uint32_t n) noexcept;
}  // namespace refcount_detail

template <typename T>
class Ref {
private:
    T* ptr_ = nullptr;
    template <typename U> friend class Ref;
    template <typename U> friend class NullableRef;

public:
    // Public alias naming the pointee type, so generic helpers (e.g. the
    // NatPy::rt::natpy_cast_object<Ref<U>> helper in object.h) can recover
    // the element type from a Ref<U> template argument. Mirrored by the SGCL
    // backend (detail/object_gc.h).
    using element_type = T;

    NATPY_RT_FORCE_INLINE explicit Ref(T* ptr) : ptr_(ptr) {
        if (!ptr_) natpy_throw_value_error("Compile-time safety breach: Assigned Null to Ref.");
    }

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
    NATPY_RT_FORCE_INLINE explicit Ref(LateInit) noexcept : ptr_(nullptr) {}

    NATPY_RT_FORCE_INLINE ~Ref() { if (ptr_) refcount_detail::obj_release(ptr_); }

    NATPY_RT_FORCE_INLINE Ref(const Ref& other) noexcept : ptr_(other.ptr_) {
        if (ptr_) refcount_detail::obj_retain(ptr_);
    }

    NATPY_RT_FORCE_INLINE Ref(Ref&& other) noexcept : ptr_(other.ptr_) {
        other.ptr_ = nullptr;
    }

    template <typename U,
              typename = std::enable_if_t<std::is_convertible_v<U*, T*>>>
    NATPY_RT_FORCE_INLINE Ref(const Ref<U>& other) noexcept : ptr_(other.ptr_) {
        if (ptr_) refcount_detail::obj_retain(ptr_);
    }

    // Its move: an upcast of a handle given up takes the reference over.
    template <typename U,
              typename = std::enable_if_t<std::is_convertible_v<U*, T*>>>
    NATPY_RT_FORCE_INLINE Ref(Ref<U>&& other) noexcept : ptr_(std::exchange(other.ptr_, nullptr)) {}

    // Every assignment releases the old pointee last: `other` may live inside it (`cur = cur.next`), and its `__del__`
    // may read this handle.
    NATPY_RT_FORCE_INLINE Ref& operator=(const Ref& other) noexcept {
        T* const next = other.ptr_;
        if (next) refcount_detail::obj_retain(next);
        T* const old = std::exchange(ptr_, next);
        if (old) refcount_detail::obj_release(old);
        return *this;
    }

    // Move-assignment: release the old pointee, steal `other`'s, leave it
    // empty -- zero counter traffic for the transferred reference. Mirrors
    // NullableRef<T>::operator=(NullableRef&&) below; the GC backend gets
    // this for free from `= default` over tracked_ptr. Without it,
    // `a = std::move(b);` binds operator=(const Ref&) and pays a full
    // release+retain pair (see docs/04-compiler-internals/refcount-elision.md).
    NATPY_RT_FORCE_INLINE Ref& operator=(Ref&& other) noexcept {
        T* const next = std::exchange(other.ptr_, nullptr);
        T* const old = std::exchange(ptr_, next);
        if (old) refcount_detail::obj_release(old);
        return *this;
    }

    NATPY_RT_FORCE_INLINE T* operator->() const noexcept { return ptr_; }
    NATPY_RT_FORCE_INLINE T* get() const noexcept { return ptr_; }
    NATPY_RT_FORCE_INLINE T& operator*()  const noexcept { return *ptr_; }
    NATPY_RT_FORCE_INLINE explicit operator bool() const noexcept { return ptr_ != nullptr; }

    // Generic read-only subscript -- mirrors the SGCL backend's own
    // operator[] (detail/object_gc.h); see its comment for the full
    // rationale (why operator[] must be a member, and why __setitem__
    // deliberately isn't unified into this via a proxy-reference).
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
    return Ref<T>(new T(std::forward<Args>(args)...));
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

// Adopts a raw `T*` that is already a live, managed object (i.e. `self`
// inside an ordinary method body -- by the time any method runs on it, the
// object is already owned by at least one other Ref<T>/NullableRef<T>
// somewhere) into a brand-new Ref<T> aliasing the same object. Emitted by
// codegen wherever a bare `self`/`cls` name is used as a first-class value
// (e.g. `return self`) rather than merely as the receiver of a method call
// or field access (those still lower to a bare `this`, unchanged). Mirrors
// exactly what Ref<T>'s own copy constructor does: manually retain() before
// handing the pointer to Ref<T>'s raw-pointer constructor, since that
// constructor (see above) ADOPTS an existing refcount rather than adding
// one -- calling it on `self` without first retaining would create a second
// independent owner of the same one reference count, causing a double-free
// once both Refs go out of scope.
template <typename T>
Ref<T> natpy_self_ref(T* self) {
    refcount_detail::obj_retain(self);
    return Ref<T>(self);
}

// Reconstructs an owning Ref<T> from a *borrowed*, non-owning `T*` -- a
// Phase-4 borrowed (`T&`) parameter, or a Phase-3 cursor local -- at a
// boundary that needs an owning handle (passing it into an `Owned`
// parameter slot, storing it, returning it). The borrow guarantees the
// pointee is live here, so this is exactly natpy_self_ref's
// retain-then-adopt: the borrow keeps one owner alive, this adds a second
// independent one. `self` keeps its own spelling (natpy_self_ref) for
// symmetry with codegen's receiver handling; this is for every other
// borrowed pointer. See docs/04-compiler-internals/refcount-elision.md.
template <typename T>
Ref<T> natpy_borrow_to_owned(T* borrowed) {
    return natpy_self_ref(borrowed);
}

// Downcasts a Ref<Base> to Ref<Derived> through NTI (runtime-type-info.md §5), looking through a variance view to
// the object it shows, and retains it for the new handle (Ref<T>'s raw-pointer constructor adopts an existing
// count). A mismatch is a NatPy ValueError.
template <typename Derived, typename Base>
Ref<Derived> natpy_downcast_ref(const Ref<Base>& src) {
    Base* raw = src.operator->();
    Derived* p = natpy_try_cast<Derived>(raw);
    if (p == nullptr) natpy_throw_invalid_cast(raw, natpy_ti_name<Derived>());
    refcount_detail::obj_retain(p);
    return Ref<Derived>(p);
}

// Nullable-source companion of natpy_downcast_ref: an `isinstance(x, Derived)` narrowing of a `Base | None` operand
// with no preceding `is not None` check. A null source is a mismatch too.
template <typename Derived, typename Base>
Ref<Derived> natpy_downcast_nullable_ref(const NullableRef<Base>& src) {
    Base* raw = src.operator->();
    Derived* p = natpy_try_cast<Derived>(raw);
    if (p == nullptr) natpy_throw_invalid_cast(raw, natpy_ti_name<Derived>());
    refcount_detail::obj_retain(p);
    return Ref<Derived>(p);
}

// Emit a universal representation for None.
constexpr std::nullptr_t None = nullptr;

template <typename T>
class NullableRef {
private:
    T* ptr_ = nullptr;
    template <typename U> friend class NullableRef;
    template <typename U> friend class Ref;

public:
    NATPY_RT_FORCE_INLINE NullableRef() noexcept : ptr_(nullptr) {}
    // Takes `nullptr` alone: the literal 0 is a null pointer constant too, and `f(0)` must not see a None here.
    template <std::same_as<std::nullptr_t> N>
    NATPY_RT_FORCE_INLINE NullableRef(N) noexcept : ptr_(nullptr) {}

    // Direct-initialization empty state for natpy_late_init_value<T>() -- mirrors
    // the SGCL backend's matching constructor (whose own comment explains
    // why the SGCL backend needs it to avoid a value-initialization hazard);
    // this backend has no such hazard, but codegen must see the identical
    // constructor selected on both backends (AGENTS.md's "byte-identical
    // C++" contract), and the observable state (null) is the same either way.
    NATPY_RT_FORCE_INLINE explicit NullableRef(LateInit) noexcept : ptr_(nullptr) {}

    NATPY_RT_FORCE_INLINE NullableRef(const Ref<T>& non_null) noexcept : ptr_(non_null.ptr_) {
        if (ptr_) refcount_detail::obj_retain(ptr_);
    }

    // Adopting move from an owning Ref<T>: steal the reference, leave the
    // source empty -- no retain/release pair. The copy form above retains;
    // this is its move companion, so natpy_borrow_to_nullable() (and any
    // codegen-emitted `NullableRef<T>(std::move(ref))` at a last use) costs
    // exactly zero counter ops for the transfer.
    NATPY_RT_FORCE_INLINE NullableRef(Ref<T>&& non_null) noexcept : ptr_(non_null.ptr_) {
        non_null.ptr_ = nullptr;
    }

    // Upcasting converting constructor (e.g. NullableRef<A> to
    // NullableRef<IBase>), null-preserving: a None stays None, a non-null
    // handle is retained. Mirrors Ref<T>'s own upcasting constructor so the
    // uniform `natpy_to_object` cast in object.h can bring a nullable handle up to
    // `object | None` (NullableRef<object>) without dropping nullness.
    template <typename U, typename = std::enable_if_t<std::is_convertible_v<U*, T*>>>
    NATPY_RT_FORCE_INLINE NullableRef(const NullableRef<U>& other) noexcept : ptr_(other.ptr_) {
        if (ptr_) refcount_detail::obj_retain(ptr_);
    }

    template <typename U, typename = std::enable_if_t<std::is_convertible_v<U*, T*>>>
    NATPY_RT_FORCE_INLINE NullableRef(NullableRef<U>&& other) noexcept : ptr_(std::exchange(other.ptr_, nullptr)) {}

    NATPY_RT_FORCE_INLINE ~NullableRef() { if (ptr_) refcount_detail::obj_release(ptr_); }

    // Copy constructor: increment reference. Without this the implicitly-
    // generated copy ctor raw-copies `ptr_` and silently LEAKS the refcount,
    // so storing a `NullableRef<T>` by value in a `std::vector` (libc++'s
    // relocation path) frees the pointee too early (heap-use-after-free). The
    // `Ref<T>` companion spells its copy ctor this way verbatim; the
    // nullability.md spec omits these members, but its intrusive-refcount
    // design REQUIRES them (the spec's own worked example `maybe_a = obj_a;`
    // would otherwise double-free). Every assignment releases the old
    // pointee last: `other` may live inside it (`cur = cur.next`), and its `__del__` may read this handle.
    NATPY_RT_FORCE_INLINE NullableRef(const NullableRef& other) noexcept : ptr_(other.ptr_) {
        if (ptr_) refcount_detail::obj_retain(ptr_);
    }

    // Move constructor: steal the reference without touching the counter.
    NATPY_RT_FORCE_INLINE NullableRef(NullableRef&& other) noexcept : ptr_(other.ptr_) {
        other.ptr_ = nullptr;
    }

    NATPY_RT_FORCE_INLINE NullableRef& operator=(const NullableRef& other) noexcept {
        T* const next = other.ptr_;
        if (next) refcount_detail::obj_retain(next);
        T* const old = std::exchange(ptr_, next);
        if (old) refcount_detail::obj_release(old);
        return *this;
    }

    NATPY_RT_FORCE_INLINE NullableRef& operator=(NullableRef&& other) noexcept {
        T* const next = std::exchange(other.ptr_, nullptr);
        T* const old = std::exchange(ptr_, next);
        if (old) refcount_detail::obj_release(old);
        return *this;
    }

    NATPY_RT_FORCE_INLINE NullableRef& operator=(std::nullptr_t) noexcept {
        T* const old = std::exchange(ptr_, nullptr);
        if (old) refcount_detail::obj_release(old);
        return *this;
    }

    NATPY_RT_FORCE_INLINE NullableRef& operator=(const Ref<T>& non_null) noexcept {
        T* const next = non_null.ptr_;
        if (next) refcount_detail::obj_retain(next);
        T* const old = std::exchange(ptr_, next);
        if (old) refcount_detail::obj_release(old);
        return *this;
    }

    // Without it `self.next = Node()` would count the new object up and down again.
    NATPY_RT_FORCE_INLINE NullableRef& operator=(Ref<T>&& non_null) noexcept {
        T* const next = std::exchange(non_null.ptr_, nullptr);
        T* const old = std::exchange(ptr_, next);
        if (old) refcount_detail::obj_release(old);
        return *this;
    }

    Ref<T> unwrap() const& {
        if (!ptr_) natpy_throw_null_pointer_exception("Attempted to unwrap None.");
        refcount_detail::obj_retain(ptr_);
        return Ref<T>(ptr_);
    }

    // Of a temporary, or of a local given up at its last use: takes the reference over.
    NATPY_RT_FORCE_INLINE Ref<T> unwrap() && {
        if (!ptr_) natpy_throw_null_pointer_exception("Attempted to unwrap None.");
        return Ref<T>(std::exchange(ptr_, nullptr));
    }

    // Unchecked companion of unwrap(), for a use the compiler's own
    // control-flow narrowing (nullability.md §4) has already proven non-null.
    NATPY_RT_FORCE_INLINE Ref<T> unwrap_unchecked() const& noexcept {
        refcount_detail::obj_retain(ptr_);
        return Ref<T>(ptr_);
    }
    NATPY_RT_FORCE_INLINE Ref<T> unwrap_unchecked() && noexcept { return Ref<T>(std::exchange(ptr_, nullptr)); }

    // Borrowing dereference (refcount-elision.md, Phase 5): the checked, non-owning companion of unwrap() for
    // a use that only dereferences the handle (`x.natpy_deref()->m()`). Same null check, same cold throw and
    // message as unwrap(), but the result is the raw pointee -- no retain, no release (and, on the GC backend,
    // no tracked_ptr copy). Sound only where the handle itself provably outlives the use (a frame-bound local no
    // callee can rebind); codegen emits it solely where the analysis proved that.
    NATPY_RT_FORCE_INLINE T* natpy_deref() const {
        if (!ptr_) natpy_throw_null_pointer_exception("Attempted to unwrap None.");
        return ptr_;
    }

    NATPY_RT_FORCE_INLINE bool is_none() const noexcept { return ptr_ == nullptr; }
    NATPY_RT_FORCE_INLINE explicit operator bool() const noexcept { return ptr_ != nullptr; }

    NATPY_RT_FORCE_INLINE T* operator->() const noexcept { return ptr_; }
    NATPY_RT_FORCE_INLINE T* get() const noexcept { return ptr_; }
};

// A list's bulk count updates (detail/ref_list_storage.h, natpy_append_repeated) for a handle that may be null:
// `n` more references to its object, and `n` fewer while the handle itself keeps one.
template <typename Handle>
NATPY_RT_FORCE_INLINE void natpy_retain_repeats(const Handle& h, size_t n) noexcept {
    if (h) refcount_detail::obj_retain_n(h.operator->(), static_cast<uint32_t>(n));
}
template <typename Handle>
NATPY_RT_FORCE_INLINE void natpy_release_repeats(const Handle& h, size_t n) noexcept {
    if (h) refcount_detail::obj_release_n(h.operator->(), static_cast<uint32_t>(n));
}

// Nullable companion of natpy_borrow_to_owned: a borrowed `T*` that may be
// null (a Phase-4 borrowed `NullableRef<T>` parameter, spelled `T*`) back to
// an owning NullableRef<T>. A null stays null; a non-null pointer is
// retained once and adopted. See docs/04-compiler-internals/refcount-elision.md.
template <typename T>
NullableRef<T> natpy_borrow_to_nullable(T* borrowed) {
    if (borrowed == nullptr) return NullableRef<T>();
    return NullableRef<T>(natpy_self_ref(borrowed));  // NullableRef(Ref&&) steals -- one retain total
}

class type;

// Every reference type in NatPy implicitly inherits this base.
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

class object {
private:
    mutable std::atomic<uint32_t> ref_count_{1};
    bool natpy_finalizable_ = false;

    // Runs the finalizer with the count pinned at 1 so `self` may be retained and released inside `__del__`; returns
    // false when the finalizer resurrected the object (a reference outlived it), leaving it alive.
    bool natpy_finalize_at_zero() const noexcept {
        ref_count_.store(1, std::memory_order_relaxed);
        // What `__del__` itself drops dies there, however deep in a chain its object is: a lock is released when its
        // holder's call ends.
        small_alloc::ThreadLists& thread = small_alloc::thread_lists;
        if (thread.finalizing < small_alloc::kDeepestFinalizer) {
            const unsigned dying = std::exchange(thread.dying, 0);
            small_alloc::DeadObject* const dead = std::exchange(thread.dead, nullptr);
            ++thread.finalizing;
            const_cast<object*>(this)->natpy_finalize();
            --thread.finalizing;
            thread.dying = dying;
            thread.dead = dead;
        } else {
            const_cast<object*>(this)->natpy_finalize();
        }
        return ref_count_.fetch_sub(1, std::memory_order_acq_rel) == 1;
    }

    void natpy_die_now() const noexcept {
        if (natpy_finalizable_ && !natpy_finalize_at_zero()) return;
        __natpy_ti__(NATPY_TI_OP_DESTROY);
    }

public:
    object() = default;
    // Not virtual: an object is destroyed as its complete class, by SGCL's allocation metadata or, under --no-gc,
    // through `__natpy_ti__(NATPY_TI_OP_DESTROY)` -- a virtual destructor would cost every class its own thunks.
    ~object() = default;
    // The key function (shared-libraries.md I3): defined by the `builtins` owner, so this class's vtable and typeinfo
    // are strong in that image rather than a weak copy in every image.
    NATPY_RT_API virtual void __natpy_key_function__();

    // Every heap object's memory. The size a `delete` passes is its complete class's (natpy_rt_destroy).
    static void* operator new(size_t n) { return small_alloc::allocate(n); }
    static void operator delete(void* p, size_t n) noexcept { small_alloc::deallocate(p, n); }
    static void* operator new(size_t n, std::align_val_t a) { return ::operator new(n, a); }
    static void operator delete(void* p, std::align_val_t a) noexcept { ::operator delete(p, a); }
    static void* operator new(size_t, void* at) noexcept { return at; }
    static void operator delete(void*, void*) noexcept {}

    // Disable copying and moving to enforce strict pointer-based lifecycles.
    object(const object&) = delete;
    object& operator=(const object&) = delete;

    void retain() const noexcept {
#if defined(NATPY_RT_REFCOUNT_STATS)
        natpy_refcount_stats_retains().fetch_add(1, std::memory_order_relaxed);
#endif
        ref_count_.fetch_add(1, std::memory_order_relaxed);
    }

    // Whether the caller's handle is the only reference: nothing else can reach the object, now or later. Acquire: what
    // other threads did before they dropped theirs is seen.
    bool natpy_unshared() const noexcept { return ref_count_.load(std::memory_order_acquire) == 1; }

    // `n` new references in one update (a list repeated `n` times).
    void retain_n(uint32_t n) const noexcept {
#if defined(NATPY_RT_REFCOUNT_STATS)
        natpy_refcount_stats_retains().fetch_add(n, std::memory_order_relaxed);
#endif
        ref_count_.fetch_add(n, std::memory_order_relaxed);
    }

    // Gives up `n` references of a caller that keeps at least one more: never the last.
    void release_n(uint32_t n) const noexcept {
#if defined(NATPY_RT_REFCOUNT_STATS)
        natpy_refcount_stats_releases().fetch_add(n, std::memory_order_relaxed);
#endif
        ref_count_.fetch_sub(n, std::memory_order_release);
    }

    void release() const noexcept {
#if defined(NATPY_RT_REFCOUNT_STATS)
        natpy_refcount_stats_releases().fetch_add(1, std::memory_order_relaxed);
#endif
        if (ref_count_.fetch_sub(1, std::memory_order_acq_rel) == 1) natpy_die();
    }

    // Finalizes and destroys the object. A chain of owners (a long linked list) dies kDeepestDeath objects at a time, so
    // its length is not limited by the stack.
    void natpy_die() const noexcept {
        small_alloc::ThreadLists& thread = small_alloc::thread_lists;
        if (thread.dying == small_alloc::kDeepestDeath) {
            thread.dead = ::new (small_alloc::allocate(sizeof(small_alloc::DeadObject)))
                small_alloc::DeadObject{this, thread.dead};
            return;
        }
        ++thread.dying;
        natpy_die_now();
        while (thread.dying == 1 && thread.dead != nullptr) {
            small_alloc::DeadObject* const next = thread.dead;
            thread.dead = next->next;
            const object* const o = static_cast<const object*>(next->object);
            small_alloc::deallocate(next, sizeof(small_alloc::DeadObject));
            o->natpy_die_now();
        }
        --thread.dying;
    }

    // The topmost `__del__` class's once-only guard initializer (`bool natpy_del_done_ = this->natpy_arm_finalizer()`):
    // marks the object so `release()` runs `natpy_finalize()` while the object is still fully formed, before any
    // destructor starts (dunder-methods.md §1). Objects without `__del__` pay one always-false byte test at death.
    bool natpy_arm_finalizer() noexcept {
        natpy_finalizable_ = true;
        return false;
    }

    // Overridden by the topmost `__del__` class; never reached for an unarmed object.
    virtual void natpy_finalize() noexcept {}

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

    // See detail/object_gc.h's matching declaration for the full rationale
    // -- identical signature/behavior/default on both memory-model backends
    // (AGENTS.md).
    virtual object* __natpy_view_target__() { return this; }
};

namespace refcount_detail {
// Resolve on `object` regardless of any pointee method also named
// `retain`/`release` (see the forward declaration above).
inline void obj_retain(const object* o) noexcept { o->retain(); }
inline void obj_release(const object* o) noexcept { o->release(); }
inline void obj_retain_n(const object* o, uint32_t n) noexcept { o->retain_n(n); }
inline void obj_release_n(const object* o, uint32_t n) noexcept { o->release_n(n); }
}  // namespace refcount_detail

// Whether `h` is the only handle of its object, whose contents may then be taken instead of copied.
template <typename T>
bool natpy_sole_handle(const Ref<T>& h) noexcept {
    return h->natpy_unshared();
}
template <typename T>
bool natpy_sole_handle(const NullableRef<T>& h) noexcept {
    return h->natpy_unshared();
}

// `D` is the object's complete class, so a non-virtual destructor is the right one (object.h has none virtual).
template <class D>
void natpy_rt_destroy(D* d) noexcept {
#if defined(__clang__)
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdelete-non-abstract-non-virtual-dtor"
#elif defined(__GNUC__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wdelete-non-virtual-dtor"
#endif
    delete d;
#if defined(__clang__)
#pragma clang diagnostic pop
#elif defined(__GNUC__)
#pragma GCC diagnostic pop
#endif
}

// Formats a boxed value for `Boxed<T>`'s repr/str overrides below. Declared
// here, defined in repr.h -- same split (and same point-of-instantiation
// reasoning) as the SGCL backend; see detail/object_gc.h.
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

// Box: wraps a value type into a fresh Ref<object>.
template <typename T>
Ref<object> natpy_box(const T& v) {
    static_assert(!natpy_is_std_optional_v<T>, "NatPy: box what a `T | None` holds, never the optional (None is null)");
    return Ref<object>(new Boxed<T>(v));
}

// Unbox: unwraps a Ref<object> back to T. Verifies the type tag matches T;
// throws TypeError if it does not. Defined in exceptions.h (not here) since
// it needs TypeError, and exceptions.h -- not object.h -- is the header that
// depends on both classes being visible; see the note at the top of this
// file.


} // namespace rt
} // namespace NatPy

// `natpy_variance_convert` (generic-variance.md §6) -- the recursive conversion
// dispatcher realizing every runtime-checker-licensed covariant/
// contravariant conversion, shared verbatim with the SGCL backend. Included
// here (rather than defined inline, and after this file's own `namespace
// NatPy::rt` closes, since variance.h opens that same namespace itself) so
// both backends stay byte-identical for this piece; must come after
// `object`/`Ref`/`NullableRef`/`Boxed`/`box` above, which every case in it
// depends on.
#include "variance.h"

