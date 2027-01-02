# Memory Model — SGCL by default, refcounting via `--no-gc`

> The memory-management foundation every NatPy reference type is built on:
> `object`, the `Ref<T>` handle, and `natpy_make_ref`. By default these are backed
> by [SGCL](https://github.com/pebal/sgcl), a concurrent mark-and-sweep
> collector vendored as a git submodule at `third_party/sgcl`; passing
> `--no-gc` to the compiler switches to NatPy's original intrusive
> atomic-refcounting backend instead. **Both backends expose the exact same
> public C++ surface** (`object`, `Ref<T>`, `NullableRef<T>`, `natpy_make_ref`,
> `natpy_downcast_ref`, `Boxed<T>`/`box`/`unbox`, `None`) — the compiler's codegen
> (`src/codegen/*`) emits identical C++ text regardless of which is selected.
> Only `runtime/include/natpy_rt/object.h` (a `#if defined(NATPY_RT_NO_GC)`
> selector over `detail/object_gc.h` / `detail/object_refcount.h`) and
> `collections.h`'s container backings differ.

## Why SGCL by default

NatPy's `--no-gc` backend uses **intrusive reference counting**: the counter
is embedded directly in the object's single allocation, avoiding
`std::shared_ptr`'s separate heap-allocated control block (two allocations per
object, two pointer dereferences per access). That design has exactly one
structural weakness: **it cannot collect reference cycles**. Two objects that
point at each other (directly, or through a container) never reach a zero
count, and leak for the life of the program.

An object that stores a closure or a bound method over itself is such a cycle:
`self.cb = lambda: self.x` and `self.cb = self.on_click` own `self`
([control-flow.md §2](../03-semantics/control-flow.md)). Under `--no-gc`, declare
the field nullable and clear it when the object is done with it:

```python
class Button:
    x: int
    cb: Callable[[], int] | None

    def __init__(self) -> None:
        self.x = 1
        self.cb = lambda: self.x   # button -> closure -> button

    def close(self) -> None:
        self.cb = None             # breaks the cycle: the last handle now frees the button
```

SGCL resolves this. It is a concurrent mark-and-sweep collector with a cheap,
lock-free write barrier — `tracked_ptr<T>` assignments cost a single atomic
store, cheaper than intrusive refcounting's atomic increment/decrement pair,
and it collects local ownership cycles that refcounting cannot. This is why
it is the default rather than an opt-in: it is strictly more capable at
comparable or lower per-assignment cost. The trade-off, and the reason to
use `--no-gc`, is **destructor timing**: SGCL's collector runs on a
background thread and destroys unreachable objects at a non-deterministic
time, never synchronously with the release of the last reference. `--no-gc` destroys
an object, on the releasing thread, as soon as its count reaches zero (a large
structure a part at a time, §4b), at the cost of leaking local cycles again. Neither backend promises *when* that is:
a resource that must live until, or be released at, a precise point belongs in
a `with` block (§4, "Object lifetime").

Both backends were validated against the same hand-written runtime unit
tests (`runtime/tests/runtime_tests.cpp`, built as two CTest targets) and the
full differential fixture suite (`tests/harness/run_tests.py`, which runs
every fixture under both backends by default — see
[testing.md](../04-compiler-internals/testing.md)).

## 1. `object` — the root of every reference type

Every reference type in a NatPy program implicitly inherits from `object`,
the root of the reference-type hierarchy: any class, interface, or boxed
value type either inherits from `object` directly or through a
virtual-inheritance chain that folds back to it exactly once (see
[classes-inheritance.md](classes-inheritance.md)).

**Default (SGCL) backend** — `object` carries no bookkeeping of its own; SGCL
tracks reachability externally via `tracked_ptr<T>`'s write barrier, not
through anything embedded in the object. `object` exists purely so NatPy's
own upcast conversions have a polymorphic root to convert through, and so
every NTI type test has one place to start: `object`'s
`virtual const TypeInfo* __natpy_ti__(unsigned op, NatpyDynTarget* dyn) const noexcept`
accessor, which every instantiable class overrides
([runtime-type-info.md §3](runtime-type-info.md)). No per-object field is
involved.

`object`'s destructor is **not virtual**, on either backend, so no class has
a virtual destructor (a hand-written runtime class derived from `object`
must not declare `~X() override`): `object` is a virtual base, and each
override of one of its virtuals would cost a virtual thunk in every class.
An object is always destroyed as its complete class instead -- by SGCL
through its own allocation metadata, and under `--no-gc` by
`__natpy_ti__(NATPY_TI_OP_DESTROY)`, whose final overrider deletes the
most-derived `D*` (`natpy_rt_destroy<D>`):

```cpp
// detail/object_gc.h
class object {
public:
    object() = default;
    ~object() = default;  // not virtual: SGCL destroys the complete class

    // Disable copying and moving to enforce strict pointer-based lifecycles
    // (same contract as --no-gc, even though SGCL itself does not require it).
    object(const object&) = delete;
    object& operator=(const object&) = delete;
};
```

**`--no-gc` backend** — the counter is embedded directly in the object's
single allocation, at a fixed, cache-friendly offset:

```cpp
// detail/object_refcount.h
#include <atomic>

class object {
private:
    mutable std::atomic<uint32_t> ref_count_{1};

public:
    object() = default;
    ~object() = default;  // not virtual: release() destroys the complete class

    object(const object&) = delete;
    object& operator=(const object&) = delete;

    void retain() const noexcept {
        ref_count_.fetch_add(1, std::memory_order_relaxed);
    }

    void release() const noexcept {
        // memory_order_acq_rel ensures thread visibility across hardware cores.
        if (ref_count_.fetch_sub(1, std::memory_order_acq_rel) == 1) {
            // `delete` of the most-derived class, through the one NTI virtual
            __natpy_ti__(NATPY_TI_OP_DESTROY);
        }
    }
};
```

- `retain()` uses `memory_order_relaxed`: increments only need to be atomic,
  not ordered.
- `release()` uses `memory_order_acq_rel`: when the count reaches zero, the
  releasing thread must observe all writes made by other threads before it
  destroys the object, and other threads must not observe the deallocation.
- `Ref<T>` / `NullableRef<T>` call `retain()` / `release()` through helpers
  typed on `const object*`, not a bare `ptr_->release()`, so a pointee
  class that declares its own ordinary method named `release`
  (`threading.Lock.release()`) does not hijack handle destruction.
  `retain` / `release` are still names to avoid for a *field* on a
  reference class.

> **Platform note:** `object` is a common identifier on some platform SDKs
> (notably Windows headers). NatPy-generated code lives entirely inside
> `NatPy::...` namespaces (see [modules.md](../03-semantics/modules.md)), so
> the name never collides with user or platform names.

## 2. The handle types — `Ref<T>`, `NullableRef<T>`, `natpy_make_ref`, `natpy_downcast_ref`

NatPy never emits raw pointers (`T*`) for reference types. Variable
declarations are translated into custom template handles — `Ref<T>` for
non-nullable references, `NullableRef<T>` for explicit `T | None` — with the
exact same public contract in both backends:

- `Ref<T>` can never hold null. Constructing one from a would-be-null source
  raises `ValueError` (`natpy_throw_value_error`, in both backends, at the
  point the null candidate is detected).
- Copy/move/upcast-converting construction and assignment behave identically
  from the caller's perspective.
- `natpy_make_ref<T>(args...)` allocates and returns a non-null `Ref<T>`.
- `natpy_downcast_ref<Derived, Base>(ref)` (and `natpy_downcast_nullable_ref`
  for a `Base | None` source) is emitted by `isinstance()`-narrowing codegen.
  It finds the `Derived` subobject through NTI (`natpy_try_cast`,
  [runtime-type-info.md §5](runtime-type-info.md)), looking through a variance
  view to the object it shows, and returns a narrowed `Ref<Derived>`. A
  mismatch raises `ValueError("Invalid cast from <class> to <target>")`, naming
  both by their Python names.
- `NullableRef<T>` — defined alongside `Ref<T>` in
  [nullability.md](nullability.md) — adds `.is_none()`, `.unwrap()` (throws
  if null), and conversions to/from `Ref<T>`.
- `NullableRef<T>::natpy_deref()` — `unwrap()`'s checked, **non-owning** twin: the
  same null test, the same cold `NullPointerException("Attempted to unwrap None.")`,
  but it returns the raw `T*` — no retain, no release (and, on the GC backend,
  no `tracked_ptr` copy). The compiler emits it only where the refcount-elision
  pass proved the handle itself outlives a pure-dereference use of a frame-bound
  local (`x.natpy_deref()->m()`; [refcount-elision.md](../04-compiler-internals/refcount-elision.md),
  Phase 5), or that nothing may store the field it reads. Both backends define it, so the emitted C++ stays byte-identical
  across them; it adds no member and changes no layout (no `abi_epoch` bump).
- A temporary or moved handle gives its reference up in every conversion: `Ref<Derived>` into `Ref<Base>`, `Ref<T>` into
  `NullableRef<T>` (built or assigned), and `std::move(x).unwrap()`.
- The trivial members of `Ref<T>` and `NullableRef<T>` (construction, copy,
  move, `->`, `*`, `bool`) are `NATPY_RT_FORCE_INLINE` (`natpy_rt/export.h`:
  `[[gnu::always_inline]]` on Clang and GCC, only a hint on MSVC), so even an
  `-O0` object file keeps no out-of-line copy of them per pointee type.

**Default (SGCL) backend** — `Ref<T>` wraps a `sgcl::tracked_ptr<T>`. SGCL's
contract -- its surface, slot states, roots, finalization, and what every
operation does when user code throws or memory runs out -- is
`third_party/sgcl/SPEC.md`; the runtime uses
nothing outside it. `Ref`'s copy/move/upcast operations delegate straight to
`tracked_ptr<T>`'s own semantics (all `noexcept`) — no manual retain/release
bookkeeping is needed. `natpy_make_ref`/`box` build through
`sgcl::make_tracked<T>`; `natpy_downcast_ref` adopts the NTI-adjusted
pointer through `natpy_self_ref` (below), since SGCL's raw-pointer
constructor re-tracks a live object directly. Every `Ref<T>` is built either from a
`sgcl::unique_ptr<T>` (what `make_tracked` returns) or from an
already-tracked pointer via a private, tag-disambiguated constructor (see
`runtime/include/natpy_rt/detail/object_gc.h` for the full definition and
why the tag is needed — `sgcl::unique_ptr<U>` converts implicitly to *both*
`sgcl::unique_ptr<T>` and `sgcl::tracked_ptr<T>`, which would otherwise make
`natpy_box()`'s construction path ambiguous). Both backends expose exactly one
sanctioned adoption path for a raw pointer that is *already* a live, managed
object: `natpy_self_ref(T* self)`, a small friend function in each backend
header used by codegen wherever `self`/`cls` is used as a first-class value
(`return self`, passing `self` to a `Ref<T>`-typed parameter, ...) rather
than merely as a method-call/field-access receiver (which still stays a
bare `this`). The refcounted backend's version manually `retain()`s before
adopting (mirroring `Ref<T>`'s own copy constructor); the SGCL backend's
goes through `sgcl::tracked_ptr<T>`'s raw-pointer constructor, SGCL's one
adoption primitive: valid for any live object, including one whose
constructor is still running (`self` escaping from a constructor), and a
fatal diagnostic for an object still owned by a `unique_ptr` or already
destroyed (SPEC.md §3.3, §5.8). See `natpy_self_ref`'s doc comment in each header for the
full rationale, and `runtime/tests/runtime_tests.cpp`'s
`test_self_ref_adoption` for the correctness proof under both backends.

**`--no-gc` backend** — `Ref<T>` wraps a raw `T*` plus manual
`retain()`/`release()` calls at every copy/move/destroy:

```cpp
// detail/object_refcount.h
template <typename T>
class Ref {
private:
    T* ptr_ = nullptr;
public:
    explicit Ref(T* ptr) : ptr_(ptr) {
        if (!ptr_) natpy_throw_value_error(
            "Compile-time safety breach: Assigned Null to Ref.");
    }
    Ref() = delete;
    Ref(std::nullptr_t) = delete;
    Ref& operator=(std::nullptr_t) = delete;
    ~Ref() { if (ptr_) ptr_->release(); }
    Ref(const Ref& other) noexcept : ptr_(other.ptr_) { if (ptr_) ptr_->retain(); }
    Ref(Ref&& other) noexcept : ptr_(other.ptr_) { other.ptr_ = nullptr; }
    template <typename U, typename = std::enable_if_t<std::is_convertible_v<U*, T*>>>
    Ref(const Ref<U>& other) noexcept : ptr_(other.ptr_) { if (ptr_) ptr_->retain(); }
    Ref& operator=(const Ref& other) noexcept { /* release old, adopt+retain new */ return *this; }
    Ref& operator=(Ref&& other) noexcept { /* release old, steal, null the source -- zero traffic */ return *this; }
    T* operator->() const noexcept { return ptr_; }
    T& operator*()  const noexcept { return *ptr_; }
    explicit operator bool() const noexcept { return ptr_ != nullptr; }
};

template <typename T, typename... Args>
Ref<T> natpy_make_ref(Args&&... args) {
    return Ref<T>(new T(std::forward<Args>(args)...));
}
```

The full, exact source for both is in
`runtime/include/natpy_rt/detail/object_gc.h` and
`runtime/include/natpy_rt/detail/object_refcount.h`.

## 3. Code generation: classes and inheritance

Because NatPy is strictly typed, inheritance maps directly to standard C++
inheritance with virtual tables — **identically in both backends**. The
compiler emits direct member variables, ensuring a linear memory layout with
no runtime lookup dictionaries. Every class and interface inherits —
directly or via virtual inheritance — from `object`.

```python
# Python (NatPy source)
class Animal:
    def speak(self) -> None:
        print("Generic")

class Dog(Animal):
    def speak(self) -> None:
        print("Bark")
```

```cpp
// C++ (emitted) equivalent — inside the module's namespace NatPy::<module> { ... }.
// This is the SAME emitted C++ regardless of --no-gc: the difference lives
// entirely in what natpy_rt/object.h's macro selector pulls in.
#include <iostream>

class Animal : public object {
public:
    virtual void speak() {
        std::cout << "Generic\n";
    }
};

class Dog : public Animal {
public:
    void speak() override {
        std::cout << "Bark\n";
    }
};
```

## 4. Lifetime example

```python
# Python (NatPy source)
my_dog = Dog()
my_dog.speak()
```

```cpp
// C++ (emitted) — identical text under both backends.
int main() {
    Ref<Dog> my_dog = natpy_make_ref<Dog>();
    my_dog->speak();
    // Upcasting works naturally due to standard C++ inheritance rules.
    Ref<Animal> generic_animal = my_dog;
    return 0;
}
```

What happens when `main()` returns differs by backend:

- **`--no-gc`:** the allocation is freed synchronously when the last handle to
  it goes away — no garbage-collection pause, ever; one release destroys at
  most some hundred objects and leaves the rest for later (§4b). Here that is at the latest
  at scope exit; the compiler may move or drop a handle earlier (below).
- **Default (SGCL):** the `Dog` becomes unreachable once both `Ref` handles
  go out of scope, but its destructor runs on SGCL's background collector
  thread at a non-deterministic later time, not synchronously at the closing
  brace.

**Object lifetime.** This is the contract on both backends, and the optimizer relies on it:

- An object is alive for as long as the program can still use it: until the last read of any name, field, element or
  capture that reaches it. No optimization frees an object the program goes on to use.
- After that last use the object may be destroyed at any moment: at once, at the end of the statement, when the
  function returns, or later. A local that is never read again keeps nothing alive. The moment, and the order in
  which several objects die, may differ from CPython's, between the two backends, with `-fno-refcount-opt`, and from
  one version of NatPy to the next. Having a `__del__`, being a lock or a file, or having hand-written C++ changes
  none of this.
- **A resource whose lifetime matters is held with `with`**, and its class implements `__enter__` and `__exit__`. The
  statement owns the context manager from before `__enter__` until `__exit__` has returned, whatever the body does with
  the name it binds, and `__exit__` runs at the end of the block on every path out of it (dunder-methods.md §9).
  `try`/`finally` with an explicit `close()` serves as well: the `finally` is a use.

A `__del__` is thus a last-resort cleanup, as Python's own language reference has it, which does not say when, or
whether, it runs. A program must not use one to mark a point in its execution. By default it runs on the collector's
thread while the program runs, so what it shares with the program needs a lock ([dunder-methods.md
§1](../03-semantics/dunder-methods.md), "Which thread runs it").

`__del__` is an ordinary virtual method; the topmost class of a `__del__`
hierarchy adds a once-only `natpy_finalize()` that runs the most-derived
`__del__` (dunder-methods.md §1 has the full semantics and mechanism). Each
backend calls it while the object is still complete:

- **SGCL** calls `natpy_finalize()` (SGCL's finalize hook, named through
  `SGCL_FINALIZE_HOOK` in `detail/sgcl_external.h` and picked up from the
  allocated type's own metadata) for every unreachable object of a `__del__`
  class *before* it clears any dead object's tracked-pointer fields or runs
  any destructor, so `__del__` reads an intact object graph (fields, and
  objects that themselves have `__del__`), as in CPython. SGCL runs the hook at
  most once per object, even if it was resurrected (SPEC.md §4.7), the
  CPython (PEP 442) rule; the hook's own once-only guard is what gives the
  `--no-gc` backend the same rule.
- **`--no-gc`** calls it from `object::release()` when the count reaches zero,
  *before* `delete`, so no destructor has started and virtual dispatch still
  resolves to the dynamic type. It is gated by a per-object flag the topmost
  class arms at construction, so objects without `__del__` add only one
  always-false byte test to their death (the flag lives in `object`'s existing
  padding). The count is held at 1 across the call; if the finalizer left a
  reference behind (resurrection) the object is not destroyed, and the guard
  keeps `__del__` from running again when it eventually dies.

Objects only ever die through `release()` (`--no-gc`) or the collector (SGCL):
containers, fields and locals all hold `Ref`/`NullableRef` handles, and no
runtime path deletes a NatPy object directly or owns one through a bare
`unique_ptr`, so no death skips the finalizer.

**At process exit** the SGCL collector stops only when the last
`natpy_rt_process_shutdown` terminates it, after the `atexit` callbacks
([shared-libraries.md I6](../04-compiler-internals/shared-libraries.md)). Its
final cycles run the finalizers of objects nothing reaches any more; an object
still reachable from a root -- a module variable -- is not finalized, so a
module-level object's `__del__` does not run at exit (CPython usually runs it
while tearing down module globals). The collector's state belongs to module
`builtins`' image, like the rest of the runtime's (`sgcl/state_impl.h`,
shared-libraries.md I1), so every image of a process shares one collector.

**Out of memory** on the SGCL backend ends the process: SGCL never throws
`std::bad_alloc`, it prints `sgcl: fatal: out of memory` and aborts (SPEC.md
§5.7), so an allocation of a managed object or a `list`/`dict`/`set` growth
that the system refuses never raises `MemoryError` (CPython raises it). A
`bytes`/`bytearray` buffer, which is not managed storage, still raises
`MemoryError` ([strings.md](../02-runtime-library/strings.md)) -- except inside
a function the compiler emitted `noexcept`, on either backend, where any
allocation failure terminates the process: noexcept inference treats
allocation as fatal so its output does not depend on the backend
([noexcept-inference.md](../04-compiler-internals/noexcept-inference.md) §2).

## 4a. Small blocks on `--no-gc`

A refcounted program allocates and frees all the time: every `str`, box and node is a block of its own. The system's
allocator takes a lock or a lookup for each, which used to be most of such a program's run time. On `--no-gc`, objects
(`object`'s own `operator new`/`delete`) and the storage of `list`, `dict` and `set` therefore come from
`natpy_rt/detail/small_alloc.h` when they are at most 256 bytes:

- Sizes are rounded up to 16-byte classes. Each thread keeps a free list per class, so an allocation or a free is a
  few instructions with no atomic operation.
- A thread's list holds at most 512 blocks; past that, half go back to a shared pool, where a thread with an empty list
  finds them. A thread that ends returns all it holds. A block may be freed by any thread.
- The pool is lock-free (`detail/block_pool.h`): no thread waits for another to allocate or to free, one that is
  suspended halfway included. Only the system's own allocator, asked for a chunk or a larger block, may make one wait.
- The pool carves its blocks out of 256 KiB chunks it never returns to the system: a program's small blocks cost its
  peak, not its current use. Larger blocks go to the system's allocator.
- The pool belongs to the `builtins` owner, so a block may cross images
  ([shared-libraries.md §3](../04-compiler-internals/shared-libraries.md)); the per-thread lists exist once per image.
- Under AddressSanitizer, ThreadSanitizer or MemorySanitizer everything goes to the system's allocator, which they watch.

**The pool's stacks.** Each size class is a stack of chains of blocks. Its head is one 64-bit word: a 32-bit index into a
table of nodes, and a 32-bit tag. A node holds its chain as an ordinary pointer. So the scheme needs no spare address
bits, which arm64's tagged pointers, a 57-bit address space or a 32-bit one would each leave a different number of, and a
thread that lost a race reads a node, which is never freed, not memory the program may be writing to.
- *ABA.* Every push adds one to the tag and a pop keeps it, so a pop is fooled only if it is suspended between its load
  and its compare-and-swap for a multiple of 2^32 pushes onto the same stack, exactly. A push hands over a thread's
  surplus, some 256 blocks freed one by one: that many take over 10^12 frees. A 20-bit tag, which is what fits beside a
  48-bit address, would allow it after some 10^8 frees, about a second of a busy program.
- *Memory order.* A push publishes with a release and a pop acquires; every change of a head is a read-modify-write, so
  the order carries over a chain of them, on arm64 and wasm as on x86-64.
- *Platforms.* It needs a lock-free 64-bit compare-and-swap, which every target has (wasm with threads included; without
  them the operations are plain ones). Shared libraries reach the one pool through the owner's functions.

SGCL allocates its managed objects itself, from pages with per-thread pools.

## 4b. Bounded release on `--no-gc`

Dropping the last reference to a tree or a list of a million objects would hold the thread for 15 to 25 ms, and freeing a
long chain by recursion would overflow its stack. On `--no-gc` (`natpy_rt/detail/release.h`) one release therefore destroys at
most 512 objects, some 10 µs of work; what is left waits, and **the thread that dropped it** destroys it bit by bit:

- each later release destroys up to 64 waiting objects besides its own;
- each refill of a thread's list of free blocks destroys up to 512 before it asks the pool for memory, and each larger
  allocation one and one more for every 256 bytes;
- a wait serves for it: `time.sleep`, `Event.wait`, `Condition.wait`, acquiring a `Semaphore`, waiting for a `Future` or
  joining a thread goes on destroying until what it waits for happens. An executor's worker does so between tasks;
- the end of a thread, `gc.collect()` and the end of the process destroy all of it.

Destructors nest at most 64 deep; an object found dead deeper than that waits for them to return. A container of more
items than the release may still destroy (`list`, `tuple[T, ...]`, `dict`, `set`) is taken apart the same way, its items
released in parts.

**Memory stays bounded.** An allocation destroys at least as much as it can hold: one object for each block it brings,
and a large list's items (32 handles that stay alive count as one object) in proportion to its size. So while anything
waits it shrinks at least as fast as new objects appear, and what waits never exceeds what the program once had alive:
a program that builds and drops over and over peaks at most at twice the memory. One that
rebuilds what it has just dropped can run a few percent slower. A thread that only drops what others
build never allocates; when it leaves something while the rest of an earlier structure still waits, it gives that earlier
rest to the process, and the next thread that allocates takes it on.

**An idle thread** that neither allocates, releases nor waits through the runtime (one inside a C++ event loop) keeps what
is left of the last large structure it dropped, and no more. Call `gc.collect()` before such a wait if that is much.

**Python code is never put off.** The analyses that let the compiler borrow a field or keep a list's storage
([store-effects.md §2](../04-compiler-internals/store-effects.md)) know what a release may run from the type it releases.
A `__del__` left over from another structure would run where they ruled it out, even inside an allocation, in the middle of
a container's own work. So nothing is put off while the process holds anything whose destruction runs Python code. A
release then destroys everything at once, however long it takes, and `__del__` runs where the last reference is dropped, on
that thread, as it would without this section. The runtime counts such things: objects with a `__del__` that has not run,
and generators suspended inside a `try` whose `finally` a close must run. A module that declares a `@value_type` with a
`__del__`, whose instances cannot be counted, ends the putting off for the whole process.

One case is left. The rest of a structure may hold an object the program still uses; the program then stores something
with a `__del__` into that object and drops it. The rest's reference was the last one, so the `__del__` turns up while the
rest is being destroyed. It does not run there: the object is kept whole until `gc.collect()` or the end of the process,
which run it on their own thread, once. After 64 such finds the process puts nothing off any more, so they cannot pile up.

What a `with` holds is released by its `__exit__`, as ever: this section only concerns memory. A native resource that hand-written C++ frees
in a destructor may be freed later, inside an allocation, and for a thread that only drops, by another thread; such a
destructor must not call back into compiled Python.

What a `__del__` itself
drops is destroyed at once, up to 16 such calls inside each other. An assignment, a
`clear()` or a deletion releases the old value last, once the variable or the container no longer shows it, so a
`__del__` that reads them sees the new state, as in CPython.

## 5. Boxing value types to `object`

Value types (`int`, `float`, `bool`, `@value_type` dataclasses) are flat C++
structs that do **not** inherit from `object` (see
[value-vs-reference.md](value-vs-reference.md)). To preserve Python's OOP
semantics — where every value is ultimately an `object` and can flow through
an `object`-typed slot (e.g. `list[object]`, `o: object`, a polymorphic
field) — the runtime provides a **boxing** mechanism modeled on C#.

`Boxed<T>` is a reference type (inherits `object`) that wraps a value type
`T`, identically shaped in both backends. Its NTI id is `T`'s own id
([runtime-type-info.md §2](runtime-type-info.md)), so a box answers type tests as
the Python type it holds, and unboxing is an exact NTI test with no per-box
tag:

```cpp
template <typename T>
class Boxed : public object {
public:
    NATPY_RT_TYPE_INFO(Boxed)
    static constexpr uint64_t natpy_type_id = natpy_type_id_v<T>;   // `int`'s id for Boxed<int64_t>
    static constexpr bool natpy_primary = true;
    T value;

    explicit Boxed(T v) : value(std::move(v)) {}

    // Boxing stays observationally transparent to type()/repr()/str()/print()/
    // format()/==/hash(): the box's own NatpyDynOps entries answer as the
    // value, so an `object`-typed slot holding `natpy_box(42)` prints `42`,
    // not the box. See value-vs-reference.md §6 and the `object` surface below.
    using natpy_own_dyn = Boxed;
    Ref<type> natpy_own_class();
    std::string natpy_own_repr_utf8();
    std::string natpy_own_str_utf8();
    std::string natpy_own_format_utf8(std::string_view spec);
    int natpy_own_eq(object* other);
    size_t natpy_own_hash();
    bool natpy_own_truthy();
    NatpyItems natpy_own_items(NatpyItemSink& sink);
};
```

`object` itself declares `natpy_dynamic_repr_utf8()`/`natpy_dynamic_str_utf8()`
(and `format`/`==`/`hash` counterparts) as the one runtime dispatch point
stringification has — the direct analogue of `__class__()` for identity. It is
needed because the repr machinery (`runtime/include/natpy_rt/repr.h`) resolves
a `Ref<T>`'s `__repr__`/`__str__` *statically*, from `T`, which says nothing
about a slot whose static type is `object`. None of these is virtual: each
calls the entry of the most-derived class's `NatpyDynOps` table, which
`__natpy_ti__` hands out ([runtime-type-info.md §3a](runtime-type-info.md)).
That entry is the `natpy_own_*` hook of a class that declares
`using natpy_own_dyn = D;` (`Boxed<T>` as above, a variance view), and
otherwise the class's own `__repr__`/`__str__` when it declares one, else
`object`'s default, CPython's `<module.ClassName object at 0x...>`
(`natpy_default_repr_utf8`).

`natpy_box<T>`/`natpy_unbox<T>` have the same public signature in both backends; only
`box`'s internals differ — the default backend builds through
`sgcl::make_tracked<Boxed<T>>(v)`, `--no-gc` through `new Boxed<T>(v)`:

```cpp
// Emitted implicitly when the destination of an assignment/expression is
// `object`.
template <typename T>
Ref<object> natpy_box(const T& v);

// An NTI lookup of the box's class (runtime-type-info.md §5): `o` must be
// exactly a `Boxed<T>` (boxes do not subclass); ValueError otherwise. Emitted
// from real `typing.cast(T, o)` (type-first, checker.cpp's bare-name `cast`
// intrinsic). The same in both backends.
template <typename T>
T natpy_unbox(const Ref<object>& o) {
    auto* boxed = natpy_try_cast<Boxed<T>>(o.operator->());
    if (boxed == nullptr) natpy_throw_value_error(std::string("cast: object is not a ") + natpy_value_type_name<T>());
    return boxed->value;
}
```

Notes (both backends):

- **Boxing is one allocation + a vtable**: cheaper than fully building a
  class, but not free. The codegen only emits `box` when the destination of a
  move/assignment is `object`; a plain `int64_t` stays a register-resident
  `int64_t` everywhere else.
- **Nullability composes**: `object | None` lowers to `NullableRef<object>`.
- **Identity of a boxed value** is the identity of the *box*, not the value
  inside: two `natpy_box(5)` calls produce distinct `Ref<object>` instances.
- A boxed value type does **not** become polymorphic over its payload — to
  call value-type methods you `unbox` first.

Full worked examples live in
[value-vs-reference.md §6](value-vs-reference.md).

## 6. Containers of reference types

`list[T]`/`dict[K, V]`/`set[T]`/`frozenset[T]` hold their
elements in different backing containers per mode — this is the one place
where the two backends need genuinely different code, not just a different
`object.h`. See
[collections.md](../02-runtime-library/collections.md#memory-model-backend-dependent-storage)
for the full explanation: in short, a `tracked_ptr<T>` living inside a plain
`std::vector`'s heap buffer isn't inside a page SGCL scans, so the default
backend uses `sgcl::vector`/`sgcl::unordered_map` (and a small
`sgcl::unordered_map`-based adapter for `set`, since SGCL has no
`unordered_set` equivalent) instead of `std::vector`/`std::unordered_map`/
`std::unordered_set`. `--no-gc` keeps the `std::` containers, except that a
list of handles is a `RefListStorage<T>` (`detail/ref_list_storage.h`), one
untyped vector of pointer-sized slots. Their memory comes from §4a's allocator.

Note that it is expected only those containers be implemented using 
backend-specific storage. The rest of the stdlib is based on and will reuse
those containers.

## 7. Runtime API summary

The runtime library exposes the following symbols — identical names and
call signatures in both backends, all documented across `01-type-system/`
and `02-runtime-library/`:

- `object` — root of every reference type (this document).
- `Ref<T>` — non-nullable handle (this document).
- `NullableRef<T>` — nullable handle ([nullability.md](nullability.md)).
- `natpy_make_ref<T>(args...)` — factory (see §2 above).
- `natpy_downcast_ref<Derived, Base>(ref)` — `isinstance`-narrowing helper (§2).
- `TypeInfo`, `natpy_try_cast<T>(p)`, `natpy_isa<T>(p)`, `natpy_exact_is<T>(p)` — NTI, the RTTI-free
  runtime type metadata every type test uses ([runtime-type-info.md](runtime-type-info.md)).
- `natpy_borrow_to_owned<T>(T*)` / `natpy_borrow_to_nullable<T>(T*)` —
  reconstruct an owning `Ref<T>` / `NullableRef<T>` from a borrowed raw
  pointer at a boundary that needs ownership (emitted by the refcount-elision
  pass at `T&`/`T*` → owning-slot transitions — see
  [refcount-elision.md](../04-compiler-internals/refcount-elision.md)).
- `Boxed<T>`, `natpy_box(const T&)`, `natpy_unbox<T>(const Ref<object>&)` — boxing (§5).
- `StringStorage` ([strings.md](../02-runtime-library/strings.md)).
- `ListStorage<T>`, `MapStorage<K, V>`, `SetStorage<T>`, `Slice`,
  `NormalizedRange`, `natpy_normalize_and_check_index`, `natpy_normalize_slice`,
  `PythonHasher`, `PythonEquator` ([collections.md](../02-runtime-library/collections.md)).
- The exception hierarchy, including `Exception`, `KeyError`, `TypeError`
  ([exceptions.md](../02-runtime-library/exceptions.md)).

The `--no-gc` compiler flag is documented in
[cli.md](../04-compiler-internals/cli.md); the vendored SGCL dependency and
its `third_party/sgcl` submodule location are documented in
[project-layout.md](../04-compiler-internals/project-layout.md).

## Refcount elision

The handle traffic described above (a `retain` per `Ref<T>` copy, a `release`
per drop, a by-value +1/−1 per reference parameter) is the *baseline*. An
ownership/borrow analysis pass —
[refcount-elision.md](../04-compiler-internals/refcount-elision.md), enabled
by default, `-fno-refcount-opt` to disable — lowers it away where it can prove
it safe: `std::move` at a value's last use (riding `Ref<T>`'s move
constructor / the move-assignment operator above), a non-owning `T&`/`T*`
parameter where the callee only reads its argument, and a bare `T&`/`T*`
alias (no handle at all) for a local that only borrows a longer-lived value.
The emitted `.h`/`.cpp` stay byte-identical across backends; soundness is
judged at the `--no-gc` bar (synchronous, observable destruction), so the
`gc` backend inherits the same lowering.

## Open design questions

None outstanding for this document.

## See also

- [value-vs-reference.md](value-vs-reference.md) — what is *not* a reference type,
  and the `Boxed<T>` boxing story end to end.
- [nullability.md](nullability.md) — the nullable companion handle `NullableRef<T>`.
- [classes-inheritance.md](classes-inheritance.md) — interfaces and virtual
  inheritance of `object`.
- [collections.md](../02-runtime-library/collections.md) — the
  backend-dependent container backing for `list`/`dict`/`set`.
- [cli.md](../04-compiler-internals/cli.md) — the `--no-gc` flag.
- [project-layout.md](../04-compiler-internals/project-layout.md) — the
  vendored `third_party/sgcl` dependency.
