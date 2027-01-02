# Collections (`list`, `dict`, `OrderedDict`, `set`, `frozenset`)

> The collection backends, negative-index normalization, slicing, slice
> assignment, unified hashing/equality, and iteration.

Collections are **reference types**: a collection is a reference-counted object
passed around via `Ref<T>`. This keeps the cheap handle on the stack while the
storage lives on the heap.

`list[T]`, `dict[K, V]`, `set[T]`, `frozenset[T]`, `bytearray`, and `bytes` are
stdlib-compiled Python classes in `runtime/python/natpy_stdlib/builtins.py`.
The thin, generic storage layer in `runtime/include/natpy_rt/collections.h`
provides `ListStorage<T>`/`MapStorage<K, V>`/`SetStorage<T>` (type aliases
over `std::vector`/`std::unordered_map`/`std::unordered_set` under `--no-gc`,
or the SGCL equivalents by default), along with `PythonHasher`/`PythonEquator`,
`natpy_normalize_and_check_index`/`natpy_normalize_slice`/`Slice`. Each stdlib class's
class-body `__emit_cpp__` block (documented in
[04-compiler-internals/cpp-glue.md](../04-compiler-internals/cpp-glue.md))
bridges into these for its raw storage field, constructor, and storage-touching
methods (`getitem`/`setitem`/`len`/`contains`/...). Everything else
(`append`, `keys`/`values`/`items`, `copy`, `__repr__`, `__iter__`, ...) is
ordinary compiled Python.

> **`dict` and `set` do not iterate in insertion order.** CPython's `dict` remembers insertion
> order and a program can lean on it; here `dict[K, V]`, `set[T]` and `frozenset[T]` are hash
> tables (`std::unordered_map`/`std::unordered_set`, or the SGCL equivalents under the default
> backend), and `for k in d`, `d.keys()`/`.values()`/`.items()`, `list(d)`, `list(s)`, `str(d)`
> and `json.dumps(d)` visit and print their entries in bucket order. That order is
> **unspecified**: it differs between the two memory-model backends (`--no-gc` and the default),
> between runs for `str` keys (hashing is by content, but not CPython's), and after a rehash. A
> program must not depend on it, including by accident -- for example, building output text,
> a save file or a hash of the contents from a `for` loop over a `dict`/`set`. Where the order
> matters, say so in the code:
>
> - write `for k in sorted(d)` / `for k, v in sorted(d.items())` / `sorted(s)` (the key type
>   needs `<`);
> - keep a `list[T]` when the order is the data (append order = insertion order);
> - use `OrderedDict[K, V]` (below) when you need a mapping that remembers insertion order,
>   including `move_to_end`/`popitem`.
>
> `==` on two `dict`s or `set`s, `in`, `len`, lookup and mutation do not depend on the order.
> (A `dict`'s order *is* the deterministic insertion order only for `OrderedDict`.)

`bytearray` uses a plain `std::vector<uint8_t>` for its raw storage field --
the exact C++ type `cython.libcpp.vector[uint8_t]` resolves to
(`sema/types.cpp`'s native-type table, [cpp-glue.md](../04-compiler-internals/cpp-glue.md)),
not the GC-backend-swapped `NatPy::rt::ListStorage<uint8_t>` alias `list[T]`
uses: `cython.libcpp.vector[T]` always compiles to plain `std::vector<T>`
regardless of memory-model backend (unlike `ListStorage<T>`, which is
`sgcl::vector<T>` under the default GC backend), and a
`std::vector<uint8_t>` has no `Ref<T>` members for the GC backend to trace,
so embedding it directly is sound under both backends -- the same
"no traced pointers inside" property that already makes
`cython.libcpp.vector[T]` safe as an ordinary local variable under both
backends (`tests/cases/cython_native.py`). The field itself is still
declared via the class-body `__emit_cpp__` mechanism (cpp-glue.md), not a
Python-syntax `_storage: vector[uint8_t]` annotation -- the compiler does
not support declaring a *class field* at the native `cython.libcpp.*`
spelling (only local variables are exercised anywhere today); this is a
documented, narrow gap, not an oversight. `bytes` and `bytearray` are siblings under one private
base (`_ByteSeq(Sequence[int])`) that owns the storage and every read-only method (§8).

`array[T]` (`runtime/python/natpy_stdlib/array.py`) is a separate generic class
(a `MutableSequence[T]`) that also backs its raw storage with a plain
`std::vector<uint8_t>` (the same type, declared the same class-body
`__emit_cpp__` way) rather than composing an actual `bytearray` instance --
avoiding a redundant extra indirection, since every element access needs the
buffer at a runtime-selected element width (its own `_tc`/`_itemsize`
fields, decoded by the single `natpy_visit_tc` typecode table), not
`bytearray`'s byte-at-a-time `getitem`/`setitem`. The two share storage
*type* and `tobytes`/`frombytes` memcpy, nothing at the class level. The
typecode is a runtime property, not part of the static type.

`typing.Iterable[T]`/`Iterator[T]`/`Sequence[T]`/`Mapping[K, V]`/
`Container[T]`/`Collection[T]`/`Reversible[T]`/`Sized` are real, pure-Python
stdlib classes in `builtins.py`. `list[T]` genuinely inherits `Sequence[T]`;
`dict[K, V]` genuinely inherits `Mapping[K, V]`; `set[T]`/`frozenset[T]`
genuinely inherit `Collection[T]` (`Sized` + `Iterable[T]` + `Container[T]`).
`isinstance(x, Sequence[int])`/`isinstance(x, Mapping[str, int])`/
`isinstance(x, Iterable[int])` against a real `list`/`dict`/`set` value is a
genuine run-time NTI test (a secondary-table lookup,
[runtime-type-info.md §5](../01-type-system/runtime-type-info.md)). `bytes`/`bytearray` inherit `Sequence[int]` through
`_ByteSeq`, so both are `Iterable[int]`/`Sequence[int]` values (§8).

`OrderedDict[K, V]` is a stdlib class (`builtins.py`) composing a `dict[K, V]`
(value storage) with a `list[K]` (insertion-order key sequence).
`dict[K, V]`'s class-body `__emit_cpp__` block provides `erase_key` so
`OrderedDict`'s `__delitem__`/`move_to_end`/`popitem` have real key removal to
call into — `dict[K, V]` itself has no Python-level key-removal method.

`str` is likewise a real stdlib-compiled Python class: `class str(Sequence[str])`
in `builtins.py` bridges a `NatPy::rt::StringStorage` field via the class-body
`__emit_cpp__` mechanism (see [strings.md](strings.md)).

## 1. Backend mappings

The table below shows the **`--no-gc`** backing (`std::` containers); see
[Memory-model backend-dependent storage](#memory-model-backend-dependent-storage)
just below for what changes under the **default SGCL-backed** memory model
([memory-model.md](../01-type-system/memory-model.md)). The method-level
specs in §2 onward (getitem/setitem, slicing, hashing, iteration) apply
identically to both — only the storage member's C++ type differs.

| NatPy collection | C++ backend (`--no-gc`) | Notes |
|---|---|---|
| `list[T]` | `std::vector<T>` | Contiguous array. Flat for value types; array of pointers for reference types. |
| `dict[K, V]` | `std::unordered_map<K, V, PythonHasher, PythonEquator>` | Standard hash map. A flat open-addressed map (`boost::unordered_flat_map`, `tsl::hopscotch_map`) is a future optimization. |
| `OrderedDict[K, V]` | *not a C++ primitive* — self-hosted stdlib Python (`builtins.py`) over `dict[K,V]` + `list[K]` | Preserves insertion order like Python's modern `dict`, via a parallel key-tracking list, so `del`, `popitem` and `move_to_end` take time linear in its length, where CPython's are constant. |
| `set[T]` | `std::unordered_set<T, PythonHasher, PythonEquator>` | Reuses `PythonHasher`/`PythonEquator` from §6. Core ops (`add`, `discard`/`remove`, `in`, `len`, iteration, `clear`, `copy`) are specified in §7 below; the richer set-algebra methods (`union`, `intersection`, ...) stay stdlib-layer. |
| `frozenset[T]` | stdlib sibling of `set[T]` over the shared `_BaseSet[T]` | Distinct nominal type, immutable by type-check-time convention. Reuses `set[T]`'s storage and core ops — see §7. |
| `tuple[T0, ..., Tn]` | `std::tuple<T0, ..., Tn>` (compiler-native, not stdlib Python) | As fundamental to the language as `list`/`dict`/`int`/`float`/`str` — its core lives in the runtime-library layer like theirs. See [tuple.md](tuple.md) for the full core spec (backend mapping, value-type treatment, sequence primitives); methods (`count`/`index`) are stdlib-layer, see [05-stdlib/tuple.md](../05-stdlib/tuple.md). Unaffected by the memory-model backend: a raw `std::tuple` value type, not a `Ref<T>`-managed collection. |
| `bytearray` | stdlib class (`natpy_stdlib/builtins.py`), a `_ByteSeq(Sequence[int])` sibling of `bytes`, over a plain `std::vector<uint8_t>` | Packed byte buffer, mutable and unhashable. Item/slice assignment, `del`, `append`/`extend`/`insert`/`pop`/`remove`/`reverse`/`clear`/`copy` and `+=`/`*=` specified in §8 below; richer methods (`decode`, ...) stay stdlib-layer. Unaffected by the memory-model backend (see below): packed bytes never hold tracked pointers. |
| `bytes` | stdlib class, a `_ByteSeq(Sequence[int])` sibling of `bytearray` (not a subclass: `isinstance(b"", bytearray)` is false and no conversion exists either way) | Immutable, hashable packed bytes over the same shared storage; it simply declares no mutator, `__setitem__` or `__delitem__`. Mirrors `frozenset`/`set` sharing `_BaseSet` in §7. See §8 below. |

### Memory-model backend-dependent storage

Under the **default SGCL backend**, the collection storage types use SGCL's
GC-aware containers to avoid external heap proxy allocations:

| Collection | `--no-gc` storage (`ListStorage`/`MapStorage`/`SetStorage`) | Default (SGCL) storage |
|---|---|---|
| `list[T]` | `std::vector<T>`; `RefListStorage<T>` for a `Ref`/`NullableRef` element (below) | `sgcl::vector<T>` |
| `dict[K, V]` | `std::unordered_map<K, V, PythonHasher, PythonEquator>` | `sgcl::unordered_map<K, V, PythonHasher, PythonEquator>` |
| `set[T]` / `frozenset[T]` | `std::unordered_set<T, PythonHasher, PythonEquator>` | `sgcl::unordered_map<T, GcSetMarker, PythonHasher, PythonEquator>` (see below) |
| `bytearray` / `bytes` | `std::vector<uint8_t>` | `std::vector<uint8_t>` (no references, so no managed storage) |

On `--no-gc`, a list of handles (`Ref<X>`, `NullableRef<X>`) is a `RefListStorage<T>`
(`natpy_rt/detail/ref_list_storage.h`): `std::vector`'s interface over one untyped vector of pointer-sized slots,
relocated bytewise, whose growth and gap handling the runtime owner compiles once. Per element type only typed
forwarding and a destroy thunk remain, where `std::vector<Ref<X>>` compiled its whole machinery for every `X` in every
translation unit that touched a list of `X`. Iterators are `T*`, so the stdlib's `std::` algorithm calls are unchanged.

`append` grows a full list from 4 items by doubling (`natpy_append_item`) on both backends: most lists are short, and
each growth step costs an allocation and a move of every item. `str.split(sep)` makes room for its pieces first.

Both `list[T]` storages are contiguous, so `list` has a `buffer_info() -> tuple[int, int]` method, following
`array.array.buffer_info`: `(address of the first element, element count)`. CPython's `list` has no such method;
it is a deviation, like the one for `bytes`/`bytearray` (§8). Native code (`__emit_cpp__`, an `extern "C"` kernel)
can read a `list[V]` of a `@value_type` record as a C array of `V` with no packing. The address is valid only while
the list is alive and not resized. It is `0` (or any value) for an empty list, and for a `list` of a reference type
it addresses the element handles, not the objects. `list[bool]` raises `TypeError`, because the `--no-gc`
`std::vector<bool>` is bit-packed. Fixture: `tests/cases/cython_value_type_layout.py`.

SGCL has no `unordered_set`. `set[T]`/`frozenset[T]`'s default-backend
storage adapts `sgcl::unordered_map<T, GcSetMarker, PythonHasher,
PythonEquator>` into a set — the mapped value is an unused marker type, and a
key-only iterator adapter (`natpy_rt_detail::GcSetIterator`, in
`runtime/include/natpy_rt/detail/gc_set_adapter.h`) dereferences to the key.
`natpy_set_storage_begin()`/`natpy_set_storage_end()` wrappers in `collections.h` unify
the iteration interface across both backends.

**Repetition.** `xs * n`, `n * xs` and `xs *= n` size the result once and copy in bulk
(`natpy_append_repeated`, `natpy_rt/collections.h`, which `tuple[T, ...]`, `bytes`, `bytearray` and
`array` share); under `--no-gc` each repeated object's count is raised once by `n`. `xs *= n` changes
`xs` itself, as in CPython. Codegen emits `[a, b] * n` as `list<T>::Repeated<2>{{a, b}, n}.make()`,
with no short list first; the braces keep Python's evaluation order. A result beyond the address space
raises what CPython raises: `MemoryError` for `list`, `tuple`, `bytearray` and `array`, `OverflowError`
for `bytes` and `str`.

## 2. Collections of nullable reference types — flat arrays of pointers

When a user declares a collection of nullable reference types, such as
`list[A | None]`, the compiler translates it into a **flat array of raw,
nullable pointers** wrapped inside the collection object. This guarantees CPU
cache locality: iterating reads contiguous pointer values with no extra
indirection.

```python
# Python (NatPy source)
animals:      list[A]          = list()   # list of non-nullable refs
maybe_animals: list[A | None]  = list()   # flat array of nullable pointers
scores:       dict[int, float | None] = dict()
```

```cpp
// C++ (emitted)
// 1. List of explicit Ref<A>. Memory: [ 64-bit ptr, 64-bit ptr, 64-bit ptr ].
Ref<list[Ref<A>]> animals = natpy_make_ref<list<Ref<A>>>();

// 2. List of NullableRef<A>. Memory: flat 64-bit raw nullable pointers.
Ref<list[NullableRef<A>]> maybe_animals = natpy_make_ref<list[NullableRef<A>]>();

// 3. Hash map of raw ints to stack-allocated std::optional. Zero heap
//    allocations when inserting payload.
using Key_t   = int64_t;
using Value_t = std::optional<double>;
Ref<dict<Key_t, Value_t>> scores = natpy_make_ref<dict<Key_t, Value_t>>();
```

The memory footprint of the flat nullable-pointer array:

```
[ Vector Storage Capacity Block ]
├── Index 0: 0x7fff1024ab00 ──► (valid Heap Object A)
├── Index 1: 0x000000000000 ──► (None / nullptr)
└── Index 2: 0x7fff1024bc30 ──► (valid Heap Object A)
```

Type narrowing plugs straight into this:

```python
# Python (NatPy source)
if maybe_animals[0] is not None:
    maybe_animals[0].speak()
```

```cpp
// C++ (emitted)
NullableRef<A> item = maybe_animals->get(0);
if (!item.is_none()) {
    Ref<A> narrow_item = item.unwrap(); // zero-overhead stack alias
    narrow_item->speak();               // native direct call
}
```

## 3. Negative-index normalization

Supporting negative indices (where `-1` is the last element) means the compiler
can no longer use raw C++ memory offsets directly. Every subscript requires
explicit index normalization and validation.

To avoid runtime code bloat, this logic is **not** emitted inline everywhere.
Instead, a highly optimized, branch-predictable helper in the runtime library
normalizes indices at the hardware level.

```cpp
#include <cstdint>
#include <stdexcept>

inline size_t natpy_normalize_and_check_index(int64_t index, size_t length) {
    // 1. Resolve Python negative index wrapping natively:
    //    if index is negative, add length; otherwise keep as-is.
    int64_t concrete_index =
        index + ((index < 0) ? static_cast<int64_t>(length) : 0);

    // 2. Strict out-of-bounds boundary validation.
    if (concrete_index < 0 ||
        static_cast<size_t>(concrete_index) >= length) {
        natpy_raise(natpy_make_ref<IndexError>("collection index out of range"));
    }

    return static_cast<size_t>(concrete_index);
}
```

### Integration with `list[T]`

The `list[T]` class in `builtins.py` bridges to `ListStorage<T>` via
`__emit_cpp__`. The `getitem`/`setitem` methods use
`natpy_normalize_and_check_index`:

```cpp
// Simplified representation of list[T]'s storage-access pattern:
// (actual code lives in builtins.py's __emit_cpp__ block)
T getitem(int64_t index) const {
    size_t safe_idx = natpy_normalize_and_check_index(index, _storage.size());
    return _storage[safe_idx];
}

void setitem(int64_t index, const T& value) {
    size_t safe_idx = natpy_normalize_and_check_index(index, _storage.size());
    _storage[safe_idx] = value;
}
```

## 4. Slicing

A Python slice consists of optional `start`, `stop`, `step`. Because NatPy is
non-nullable by default, these map to `std::optional<int64_t>`. The slice is
emitted as a lightweight **value type**.

### `slice` as a value

Slice syntax builds a real, first-class `slice` -- a `@value_type` class in
`builtins` (`start`/`stop`/`step`, each `int | None`) with CPython's own
`slice(stop)` / `slice(start, stop[, step])` construction, `==`/`hash`/`repr`,
and `indices(length)`. It is what a subscript hands the receiver's item
dunder, so it can equally be stored, passed (`def take(xs: list[int], s:
slice)`), `isinstance()`-tested, and used as a key: `xs[s]`, `xs[s] = vs`,
`del xs[s]` behave exactly like the syntax they came from. It converts to the
runtime's own `Slice` (below), so the native container operations take it
directly.

### The `Slice` value type

```cpp
#include <optional>
#include <cstdint>

// Emitted as a pure, lightweight value type.
struct Slice {
    std::optional<int64_t> start;
    std::optional<int64_t> stop;
    std::optional<int64_t> step;

    Slice(std::optional<int64_t> start_val = std::nullopt,
          std::optional<int64_t> stop_val  = std::nullopt,
          std::optional<int64_t> step_val  = std::nullopt)
        : start(start_val), stop(stop_val), step(step_val) {}
};
```

### Slice bounds normalization

Python slicing never throws `IndexError`: out-of-bounds values are clamped. The
runtime library provides a normalizer that implements Python's rules (including
the `step == 0` error).

```cpp
#include <algorithm>

struct NormalizedRange {
    int64_t start;
    int64_t stop;
    int64_t step;
    int64_t length;
};

inline NormalizedRange natpy_normalize_slice(const Slice& slice, int64_t bounds_len) {
    int64_t step = slice.step.value_or(1);
    if (step == 0) natpy_raise(natpy_make_ref<ValueError>("slice step cannot be zero"));

    int64_t def_start = (step > 0) ? 0 : bounds_len - 1;
    int64_t def_stop  = (step > 0) ? bounds_len : -1;

    int64_t start = slice.start.has_value() ? *slice.start : def_start;
    int64_t stop  = slice.stop.has_value()  ? *slice.stop  : def_stop;

    // Handle negative wrapping bounds.
    if (start < 0) start = std::max<int64_t>(start + bounds_len, 0);
    else           start = std::min<int64_t>(start, bounds_len);

    if (stop < 0) stop = std::max<int64_t>(stop + bounds_len, (step > 0) ? 0 : -1);
    else          stop = std::min<int64_t>(stop, bounds_len);

    // Calculate length of the final sliced output array.
    int64_t length = 0;
    if (step > 0 && start < stop) {
        length = (stop - start + step - 1) / step;
    } else if (step < 0 && start > stop) {
        length = (start - stop + (-step) - 1) / (-step);
    }

    return NormalizedRange{start, stop, step, length};
}
```

### Overloaded `getitem` for slicing

Because C++ supports function overloading, the two `@overload` implementations
map directly to two `getitem` methods. Slicing returns a brand-new,
shallow-copied `list[T]`.

```cpp
// Simplified representation of list[T]'s slicing pattern:
// (actual code lives in builtins.py's __emit_cpp__ block)

// Overload 1: __getitem__(self, index: int) -> T
T getitem(int64_t index) const {
    size_t safe_idx = natpy_normalize_and_check_index(index, _storage.size());
    return _storage[safe_idx];
}

// Overload 2: __getitem__(self, index: slice) -> list[T]
//   Returns a brand-new, shallow-copied list.
Ref<list[T]> getitem(const Slice& slice) const {
    NormalizedRange r = natpy_normalize_slice(slice,
                                         static_cast<int64_t>(_storage.size()));
    auto new_list = natpy_make_ref<list[T]>();
    new_list->_storage.reserve(r.length);

    int64_t curr = r.start;
    for (int64_t i = 0; i < r.length; ++i) {
        new_list->_storage.push_back(this->_storage[curr]);
        curr += r.step;
    }
    return new_list;
}
```

### Slice assignment (`__setitem__` overload)

Slice assignments change the container's size dynamically. The
`setitem(const Slice&, ...)` method handles the resizing math. As in CPython,
the assigned value is any `Iterable[T]` -- a list, a tuple (a fixed one is
converted to `tuple[T, ...]` at the store, tuple.md §6), a generator: the
checker types a list slice *store* as that `Iterable[T]` slot, while a slice
read stays a `list[T]`.

```cpp
// Simplified representation of list[T]'s slice assignment pattern:

// Overload 1: normal element modification.
void setitem(int64_t index, const T& value) {
    size_t safe_idx = natpy_normalize_and_check_index(index, _storage.size());
    _storage[safe_idx] = value;
}

// Overload 2: slice assignment [start:stop:step] = any Iterable[T].
void setitem(const Slice& slice, const Ref<_Iterable<T>>& iterable) {
    // The items are taken first (CPython's PySequence_Fast), so `xs[:] = xs`
    // reads the old ones.
    auto replacement = natpy_make_ref<list<T>>();
    for (auto it = iterable->__iter__(); it->__next__();)
        replacement->_storage.push_back(it->__value__());
    NormalizedRange r = natpy_normalize_slice(slice,
                                         static_cast<int64_t>(_storage.size()));

    // Python constraint: for non-1 step slices, replacement size MUST
    // perfectly match the range length.
    if (r.step != 1 &&
        static_cast<int64_t>(replacement->_storage.size()) != r.length) {
        natpy_raise(natpy_make_ref<ValueError>(
            "attempt to assign sequence of size mismatched "
            "to extended slice"));
    }

    if (r.step == 1) {
        // Contiguous slice replacement via standard vector iterators.
        auto start_it = _storage.begin() + r.start;
        auto stop_it  = _storage.begin() + r.stop;
        _storage.erase(start_it, stop_it);
        _storage.insert(_storage.begin() + r.start,
                        replacement->_storage.begin(),
                        replacement->_storage.end());
    } else {
        // Non-contiguous extended slice: in-place scatter overwrite.
        int64_t curr = r.start;
        for (size_t i = 0; i < replacement->_storage.size(); ++i) {
            _storage[curr] = replacement->_storage[i];
            curr += r.step;
        }
    }
}
```

### Unbounded step loops (`[::-1]`)

Because `natpy_normalize_slice` deduces negative/empty parameters correctly,
reverse lookups work automatically — no special compiler handling. `my_list[::-1]`
emits `my_list->getitem(Slice(std::nullopt, std::nullopt, -1))`; the normalizer
sets `def_start = bounds_len - 1`, `def_stop = -1`, and the iterator walks
backward.

## 4a. Builtin containers are final

`list`, `dict`, `OrderedDict`, `set`, `frozenset` and `tuple[T, ...]` -- like
`str`, `bytes`, `bytearray` and `array.array` ([§8](#8-bytes--bytearray--sibling-sequenceint-classes-over-shared-storage),
[strings.md](strings.md)) -- are `@final` classes, emitted as C++ `final`
([classes-inheritance.md §2a](../01-type-system/classes-inheritance.md)), and
subclassing one (`class L(list[int])`, bare, subscripted or module-qualified)
is a compile-time error. This is a deliberate deviation from CPython.

The reason is performance. These types are on nearly every hot path, and every
Python-level method of a class is otherwise a C++ `virtual`. Because the class
is final, a call such as `xs.append(v)`, `d.get(k)` or `s.add(x)` through a
`list[T]`/`dict[K, V]`/`set[T]`-typed reference is a direct call. The method
bodies live in the stdlib bundle's header templates, so at `-O2`/`-O3` the C++
compiler inlines them. A method of a final class that overrides nothing is not
even `virtual`. Subscripts, `len()`, `in` and `for` on a receiver of the
container's own static type already lower straight to storage access (§1, §3,
§5); finality also makes that lowering exact, because no override can exist
for it to bypass.

To specialize a container, use composition (a class holding a `list[T]`
field), or derive from the abstract collection bases, which stay ordinary
virtual classes: `Sequence[T]`/`MutableSequence[T]`, `Mapping[K, V]`/
`MutableMapping[K, V]`, `Set[T]`/`MutableSet[T]` (§9). As in CPython, `key in m` of a class derived from
`Mapping` asks its `__getitem__`, and `m.pop(key)` raises `KeyError` for a missing key. Future `Counter`,
`defaultdict`, `UserList` and `UserDict` follow the same rule
([scope-triage.md](../05-stdlib/scope-triage.md)).

`array.array` (`runtime/python/natpy_stdlib/array.py`) is final for the same reason: its element
store `a[i] = v` is the native non-virtual `setitem`, so subclassing it is the same compile-time error.

A container's operations that CPython implements without calling another
overridable method -- `list.extend` and `+=` (no `append`), `dict.__or__` (no
`copy`), `set`'s operators and `*_update` methods -- share `_natpy_*` helpers
in `builtins.py`.

`list(xs)` and `xs.extend(ys)` of a list with the same element type copy its storage, with no iterator between
(`natpy_add_list`). `list(xs)` takes the storage instead when `xs` is the list's only handle -- a temporary, or a local at
its last use -- as `tuple(xs)` does ([tuple.md](tuple.md) §6), so `sorted([...])` and `list(sorted(xs))` copy no items.

## 4b. Sorting

`list.sort` and `sorted` are stable, `reverse=True` included: equal items keep their order. What they run of the
program's, they run as CPython does (`natpy_sort_items`, `natpy_sort_items_by_key`, `collections.h`):

- `key` is called once per item, in order, before any comparison. If it raises, the list is unchanged. The keys wait in a
  list of their own, which keeps them alive.
- Only positions move while a `__lt__` may run, and the items once at the end: if a `__lt__` raises, every item is where
  it was (CPython leaves them in some order).
- A `key` or `__lt__` that reads the list finds it empty. One that puts something in it makes the sort raise
  `ValueError("list modified during sort")` at its end; the list then holds its own items, sorted.

How many comparisons run, and of which items, is unspecified in both.

## 5. Iteration (`for x in list:`)

To make a `list[T]` work with C++ range-based `for`, the runtime library
exposes global non-member `begin()` / `end()` that redirect to the underlying
storage iterators.

```cpp
// Global non-member functions for range-based for.
template <typename T>
auto begin(const Ref<list[T]>& list_ref) {
    if (!list_ref) throw std::runtime_error(
        "NullPointerException: Iterating over None");
    return list_ref->_storage.begin();
}

template <typename T>
auto end(const Ref<list[T]>& list_ref) {
    return list_ref->_storage.end();
}
```

```python
# Python (NatPy source)
items: list[int] = list()
for item in items:
    process(item)
```

```cpp
// C++ (emitted) — completely native loop, zero lookup overhead per iteration.
Ref<list<int64_t>> items = natpy_make_ref<list<int64_t>>();
for (int64_t item : items) {
    process(item);
}
```

## 6. Unified hashing for `dict` / `OrderedDict`

To support both value types and reference types as keys, the runtime library
provides `PythonHasher` and `PythonEquator`, passed to the underlying hash map
storage.

- **Value types** (`int`, `@value_type` dataclasses): hashed and compared by
  structural field contents.
- **Reference types** (standard classes): hashed and compared by **heap
  pointer address** (object identity), unless a custom `__hash__` / `__eq__`
  is explicitly overridden -- or synthesized by `@dataclass`: a frozen
  dataclass hashes and compares by its fields, and a non-frozen `eq=True` one
  is unhashable (`TypeError`), exactly as in CPython
  ([classes-inheritance.md §5a](../01-type-system/classes-inheritance.md)).
- **Callables** (`Callable[...]`, `NatPy::rt::Function`): hashed and compared by
  their recorded identity — a plain function by its address, a bound method
  by its (receiver, method) pair; a lambda, a closure or a bound method of a
  `@value_type` has none, so hashing or
  comparing two of them raises `ValueError`
  ([operators-dunders.md §9](../03-semantics/operators-dunders.md),
  [runtime-type-info.md §8](../01-type-system/runtime-type-info.md)).
- **Strings**: hashed and compared by **content** — specifically, `str.__hash__`
  hashes the raw UTF-8 bytes (`StringStorage::bytes()`) in one pass, with no
  decode step (see [strings.md](strings.md)). Hash values are therefore not
  the same numbers CPython's own (per-process-randomized) `str` hash would
  produce; no NatPy program should depend on the specific hash value or on
  `dict`/`set` iteration order for `str` keys, exactly as no CPython program
  should depend on `hash(str)` being stable across runs.

The reference-type overload of `PythonHasher`/`PythonEquator` (`Ref<T>`) is
concept-gated (`NatpyHasDunderHash`/`NatpyHasDunderEq` from
`dunder_concepts.h`): if `T` has a compiled `__hash__(self) -> int` and/or
`__eq__(self, other) -> bool` method, calling it is preferred over identity.
This is a generic mechanism that applies to any compiled reference type.
The Python-visible `str` (`builtins::str`, a real stdlib class) has
compiled `__hash__`/`__eq__` of its own, so `Ref<builtins::str>` keys route
through the concept-gated generic path above: `dict[str, V]`'s key type
renders as `Ref<builtins::str>` at the C++ level, content-hashed and compared
through the generic dunder dispatch.

**Deliberate simplification vs. CPython:** overriding `__eq__` without
`__hash__` does not implicitly make a class unhashable here — each dunder is
dispatched independently. See `AGENTS.md`'s deliberate-deviations list.

```cpp
// Unified hash dispatcher (from collections.h).
struct PythonHasher {
    template <typename T>
    size_t operator()(const Ref<T>& obj) const noexcept {
        if constexpr (NatpyHasDunderHash<T>) {
            return static_cast<size_t>(obj->__hash__());
        } else {
            return std::hash<const void*>()(
                static_cast<const void*>(obj.operator->()));
        }
    }

    size_t operator()(int64_t val) const noexcept {
        return std::hash<int64_t>()(val);
    }
};

// Unified equality dispatcher (from collections.h).
struct PythonEquator {
    template <typename T>
    bool operator()(const Ref<T>& lhs, const Ref<T>& rhs) const noexcept {
        if constexpr (NatpyHasDunderEq<T>) {
            return lhs->operator==(rhs);
        } else {
            return lhs.operator->() == rhs.operator->();
        }
    }

    bool operator()(int64_t lhs, int64_t rhs) const noexcept {
        return lhs == rhs;
    }
};
```

### `keys()`, `values()` and `items()`

Of a `dict` or an `OrderedDict` they give live views (`_dict_keys[K, V]`, a `KeysView[K]`, and its siblings): one can be
kept, read again, measured with `len` and asked with `in`, and shows later changes. The views of the keys and the items are
`collections.abc.Set`s: `==`, `<=`, `&`, `|`, `-`, `^` and `isdisjoint` take another set or view, and the algebra gives a
`set`. None is an iterator (`next(iter(d.keys()))`).

`Mapping.keys()`, `.values()` and `.items()` are declared `-> Iterable[...]`, so that a class may override them with a
view, an iterator or a generator; what a `Mapping[K, V]` variable gives is therefore only iterated. The checker binds a
call on a `dict` or an `OrderedDict` to `_natpy_keys` and its siblings, which name the view.

### Equality across classes

`dict == dict` of one type compares entries, in any order; `OrderedDict == OrderedDict` compares them in order. A class of the
user's own that derives from `Mapping` or `Set` and declares no `__eq__` compares by its items as CPython's mixins do, which
calls its `__iter__` and `__getitem__`. Two containers held as `object`, whatever their element types, compare the same way:
each hands its items to a sink (`natpy_put_items`) and `natpy_container_objects_eq` compares them. (Statically typed ones:
[operators-dunders.md §8](../03-semantics/operators-dunders.md).)

### Instantiating complex dictionaries

```python
# Python (NatPy source)
user_balances: dict[Account, int] = dict()
lookup_table: dict[str, Account | None] = dict()
```

```cpp
// C++ (emitted) — dict[K, V] uses MapStorage<K, V> internally.
Ref<dict<Ref<Account>, int64_t>> user_balances =
    natpy_make_ref<dict<Ref<Account>, int64_t>>();

Ref<dict<Ref<builtins::str>, NullableRef<Account>>> lookup_table =
    natpy_make_ref<dict<Ref<builtins::str>, NullableRef<Account>>>();
```

`dict(x)` over a mapping (a `dict` or any `Mapping[K, V]`) copies its entries: it is the `{**x}` display (§10), and
either of them alone, over a `dict` of the same types, is that dict's direct copy (`_natpy_copy`, what `.copy()`
runs). Any other `x` is an iterable of `(key, value)` pairs. `dict(a=1)` is not supported.

## 6a. Membership and search take an operand of any type

CPython's `__contains__(self, key: object)` accepts anything: `x in c`,
`seq.index(x)`/`count(x)` answer "is there an element equal to `x`", never "is `x` of
the element type". NatPy matches that, without ever taking a C++ conversion that could
change the operand's value:

An item's `__eq__` may change the list being searched or compared. Where the item's type can run user code, `in`, `index`,
`count`, `remove` and `==` read the list live: by index, against its current length, each item held while it is
compared. Items that cannot (numbers, `str`, enums, a `@value_type` whose `==` is synthesized over such fields) are
scanned in place (`natpy_pure_eq_v`).

- An operand of the exact element type hashes/compares directly, the fast path.
- Any other operand is first reduced to the element type it *holds at runtime*
  (`natpy_lookup_key`, collections.h): a reference upcast, an NTI downcast back down,
  an unboxed value, or a number the element type can represent exactly. `1.0 in {1}` is
  `True`, `1.5 in {1}` is `False` (never a silent truncation to `1`), `True in {1}` is
  `True`. A fixed-shape tuple and a `tuple[T, ...]` convert into each other element by element under the same
  rule; a linear search among `tuple[T, ...]` elements compares the fixed tuple in place, without building one.
- When it holds no such element (a `Base` that is not the `Node` the set stores), only a
  cross-type `__eq__` can still match, so the container falls back to Python `==` against
  same-hash elements (`natpy_py_eq`, which dispatches both operands' runtime `__eq__`,
  reflected as CPython's NotImplemented fallback does). A *value* operand can never equal
  a handle that holds no such value, so no scan is done there at all.

An empty `dict` or `set` may answer without hashing the operand (libc++ does), so a user `__hash__` that raises
may go unnoticed there.

**Deliberate deviation: a key's `__hash__` and `__eq__` must not change the dict or set it is looked up in.** CPython
notices and starts the lookup again; NatPy's goes on in storage that may be gone, undefined behavior, since noticing would
cost every lookup of a class's keys. Lists are read live, so an `__eq__` may change the list being searched.

`str` is the one container CPython restricts: `x in "abc"` requires a `str` operand and
raises `TypeError` otherwise, so NatPy rejects a statically non-`str` operand outright.

## 7. `set` / `frozenset` — `SetStorage<T>` backing

> Under the default SGCL backend, this uses `sgcl::unordered_map`-based
> `SetStorage<T>` instead (SGCL has no `unordered_set` equivalent) — see
> [Memory-model backend-dependent storage](#memory-model-backend-dependent-storage)
> above. Everything below applies to both backends.

`set[T]` and `frozenset[T]` use `SetStorage<T>` (alias for
`std::unordered_set` under `--no-gc`, `sgcl::unordered_map` under SGCL) with
`PythonHasher`/`PythonEquator` from §6.

`set[T]` and `frozenset[T]` are **siblings**, exactly as in CPython: both derive the
internal `_BaseSet[T]` (builtins.py), which owns the storage plus everything read-only
(`in`, `len`, iteration, `isdisjoint`/`issubset`/`issuperset`, `==` and the subset
partial order `<`/`<=`/`>`/`>=`). Neither is assignable where the other is expected --
a frozenset can never reach a mutating method, and `isinstance(fs, set)` is `False`, as
in CPython. Each sibling declares the operations whose result is its own type
(`copy`, `union`/`intersection`/`difference`/`symmetric_difference`, `|`/`&`/`-`/`^`)
so `frozenset | set` is a frozenset and `set | frozenset` is a set, again as in CPython;
the mutators (`add`/`discard`/`remove`/`pop`/`clear`, the `*_update` family and the
in-place operators) exist only on `set[T]`.

**What's core (this document) vs. stdlib-layer:**

- **Core**: the raw storage primitives `_BaseSet[T]` bridges to (`insert_item`,
  `erase_item`, `len`, iteration, and `natpy_contains`, the membership template that
  accepts an operand of any static type -- see §6a).
- **Stdlib-layer**: everything else, written
  as ordinary NatPy Python over those primitives -- the set-algebra methods (`union`,
  `intersection`, `difference`, `symmetric_difference`, their `*_update` counterparts,
  `isdisjoint`, `issubset`, `issuperset`) and the operators (`|`, `&`, `-`, `^` and the
  in-place forms).

`set(x)`/`frozenset(x)` adds each element of `x`. A fixed tuple is unrolled slot by slot and a `range` counted, both
with no intermediate container and with room reserved for the elements where the backend's map can reserve; the
element type is the join of the tuple's slots, or the use site's (`x: set[object] = set((1, "a"))`).

### Storage semantics

```cpp
// Simplified representation of set[T]'s core operations:
// (actual code lives in builtins.py's __emit_cpp__ block)
void add(const T& item) { _storage.insert(item); }

// Python: KeyError if item is absent.
void remove(const T& item) {
    if (_storage.erase(item) == 0) {
        natpy_raise(natpy_make_ref<KeyError>("Key error"));
    }
}

// Python: no error if item is absent.
void discard(const T& item) { _storage.erase(item); }

bool contains(const T& item) const {
    return _storage.find(item) != _storage.end();
}

size_t len() const noexcept { return _storage.size(); }

void clear() { _storage.clear(); }

Ref<set[T]> copy() const {
    auto new_set = natpy_make_ref<set[T]>();
    new_set->_storage = _storage;
    return new_set;
}
```

`frozenset[T]` declares no mutator at all, so immutability needs no type-check-layer
gate to hold: `fs.add(1)` has no method to resolve. The checker still names the shape
("'add' is not supported on frozenset[T]: frozenset is immutable") rather than letting
the generic "object has no attribute" diagnostic answer it.

```python
# Python (NatPy source)
seen: set[int] = set()
seen.add(3)
seen.add(3)          # no-op, already present
present = 3 in seen  # True
seen.discard(9)      # no-op, 9 absent
for x in seen:
    process(x)
```

```cpp
// C++ (emitted)
Ref<set<int64_t>> seen = natpy_make_ref<set<int64_t>>();
seen->add(int64_t{3});
seen->add(int64_t{3});
bool present = seen->contains(int64_t{3});
seen->discard(int64_t{9});
for (const int64_t& x : seen) {
    process(x);
}
```

### Iteration

Uses `natpy_set_storage_begin()`/`natpy_set_storage_end()` wrappers from `collections.h`
to provide a unified iteration interface across both memory-model backends.

### `frozenset` immutability and hashability

Unlike plain `set`, `frozenset` is hashable (frozensets may nest inside other sets or
serve as dict keys): its hash combines element hashes via the `hash()` builtin
intrinsic, order-independently, so two equal frozensets always hash alike.

## 8. `bytes` / `bytearray` — sibling `Sequence[int]` classes over shared storage

`bytes` and `bytearray` are stdlib-compiled Python classes
(`runtime/python/natpy_stdlib/builtins.py`) deriving from one private abstract
base, `_ByteSeq(Sequence[int])`, exactly as CPython's two byte types are
siblings rather than a subclass pair:

```python
class _ByteSeq(_Sequence[int]):
    __emit_cpp__("protected: std::vector<uint8_t> _storage; ...")   # one packed vector

    def __init__(self, source: int | Iterable[int] | str | None = None,
                 encoding: str = "", errors: str = "strict") -> None: ...
    def __len__(self) -> int: ...       def __bool__(self) -> bool: ...
    def __contains__(self, key: object) -> bool: ...   # int, or a bytes/bytearray subsequence
    def __iter__(self) -> Iterator[int]: ...            def __reversed__(self) -> Iterator[int]: ...
    def __eq__/__lt__/__le__/__gt__/__ge__(self, other: _ByteSeq) -> bool: ...
    def hex/decode/count/find/rfind/index/rindex/startswith/endswith/is*(...): ...
    # private helpers (_case/_strip/_split/_replace/_join/...) build a `bytes`

class bytes(_ByteSeq):        # __getitem__ (int | SupportsIndex | slice), __hash__, __add__, __mul__, __rmul__,
                              #   upper/lower/strip/split/replace/join/... returning bytes, fromhex/maketrans
class bytearray(_ByteSeq, MutableSequence[int]):
                              # + __setitem__/__delitem__, append/extend/insert/pop/remove/reverse/clear/copy,
                              #   __iadd__/__imul__, the same method surface returning bytearray;
                              #   __hash__ raises TypeError
```

- **Siblings, no conversion.** `bytes` has no `append`, `copy`, `__setitem__` or
  `__delitem__`, so every mutation attempt is an ordinary checker diagnostic (no attribute /
  `'bytes' object does not support item assignment` / `cannot delete subscript`) -- there is no
  name-based immutability gate. `b: bytes = bytearray(...)` (and the reverse) is a type error;
  `bytes(ba)`/`bytearray(b)` copy. `==`/ordering/`in`/`+` accept either sibling (the parameter is
  the common ancestor `_ByteSeq`); `b"ab" + bytearray(b"cd")` is a `bytes`, `bytearray + bytes` a
  `bytearray`.
- **Real constructors.** `bytes()`, `bytes(n)` (zero bytes), `bytes(iterable_of_ints)` (each element
  range-checked, `ValueError: byte must be in range(0, 256)`), `bytes(text, encoding[, errors])`
  (the shared codec, strings.md §8; unknown encodings raise `LookupError`) are one `__init__` whose first parameter is a union
  (unions.md §1, expanded into one C++ overload per arm), so `bytes(1.5)` and `bytes(["a"])` are
  "no @overload accepts argument types" diagnostics. The `None` default is the only default every
  arm can share; the first-arm expansion alone keeps it so a bare `bytes()` is unambiguous.
- **Sequence conformance.** Both are `Iterable[int]`/`Sequence[int]`: iteration goes through
  `__iter__`, so a loop variable is a real `int` (`for b in data: b << 40` does not overflow a
  `uint8_t`), and `sum`/`sorted`/`zip`/`enumerate`/`reversed`/`list`/comprehensions all work.
- **Subscripts.** A *read* `b[i]` (an `int`) / `b[a:b:c]` (the receiver's own class) lowers to the
  native `getitem(int64_t)`/`getitem(Slice)` like `list`'s; the `Sequence`-typed `__getitem__`
  overload set is declared identically to every other `_Sequence` (unions.md §4) and a slice
  through it returns a `Sequence[int]`. An element store `ba[i] = v` (an `int`, `bool` or `SupportsIndex` key) is the native
  `setitem(int64_t, int64_t)` (`ValueError: byte must be in range(0, 256)` before `IndexError`, as before);
  a slice store or `del` lowers to the declared item
  dunders (`bytearray.__setitem__`/`__delitem__` -- `int`, `SupportsIndex` and `slice` arms), so a
  class that declares none rejects it (`'X' object does not support item assignment`,
  `cannot delete subscript: class 'X' does not define '__delitem__'`, for `str`/`set`/`range`
  and user classes alike). `x[k] op= v` resolves `__setitem__` the same way, so `b[0] += 1` on a
  `bytes` is rejected too. Slice assignment takes any `Iterable[int]` (a snapshot first, so
  `ba[:] = ba` works; a stepped slice needs exactly as many values as it selects).
- **Hashing.** `bytes.__hash__` hashes the raw bytes (`PythonHasher` picks it up), so `bytes` is a
  usable `dict`/`set` key. `bytearray.__hash__` raises `TypeError: unhashable type: 'bytearray'`;
  `hash(ba)`, and a `dict[bytearray, V]`/`set[bytearray]` insertion under either backend, raise it
  catchably.
- **Literals.** `b"..."` is a function-static `const uint8_t[]` copied once into a fresh `bytes`
  (`natpy_assign_bytes`), correct for embedded NUL/`\xff` bytes; a `b"..."` parameter or dataclass
  field default renders the same expression.
- **`repr`** is CPython's: printable ASCII as is, `\t \n \r \\` and `\xHH` escapes, the quote
  that needs the fewest escapes; `bytearray(b'...')` for the mutable type.
- **Truthiness** is `__bool__` (non-empty), dispatched generically for any class declaring
  `__bool__` (dunder-methods.md §3), not by a builtin-name list.

`array[T]` keeps its own storage rather than composing a `bytearray`; `tobytes()`/`frombytes()`
(`b: bytes | bytearray`) cross into it through `_ByteSeq`'s `natpy_assign_bytes`/`natpy_storage`
as plain memcpy.

- **Method surface.** Every CPython `bytes`/`bytearray` method except the `memoryview`-flavored
  ones is implemented. Search (`find`/`rfind`/`index`/`rindex`/`count`) takes an `int` or a
  bytes-like needle and CPython's `ADJUST_INDICES` bounds (negative counts from the end, a
  `start` past the end is a miss; the empty needle matches at `start`/`end`);
  `startswith`/`endswith` also take a tuple of affixes. `count`/`index` take an `object` needle
  (a union parameter would make an overload set that cannot hide `Sequence`'s generic mixins),
  so a wrong-typed needle is a runtime `TypeError` as in CPython, not a compile error.
  `split`/`rsplit`/`splitlines`/`partition`/`rpartition`/`strip` family/`replace`/`join`/
  `removeprefix`/`removesuffix`/`center`/`ljust`/`rjust`/`zfill`/`expandtabs`/`translate`/
  `maketrans`/case methods/`is*` predicates follow CPython's ASCII-only semantics
  (line breaks for `splitlines` are `\n`, `\r`, `\r\n` only). `hex(sep, bytes_per_sep)` and
  `fromhex` build one buffer / accept CPython's whitespace rules and error texts.
- **One implementation per algorithm.** The algorithms are static helpers on `_ByteSeq`
  operating on `std::vector<uint8_t>`; each public method of a sibling forwards to a private
  `_ByteSeq` method that yields a `bytes` and wraps it in its own kind (a reference class has no
  covariant return type, so `bytearray.upper()` cannot simply inherit `bytes`'s). `bytearray`
  results therefore cost one extra copy.
- **`%`.** `bytes % args` is a compiler-recognized operator (strings.md §8), not a dunder.
- **`==` against `object`.** `bytes`/`bytearray` compare by content across the two siblings, also
  through an `object`-typed operand (`natpy_dynamic_eq_of`, the class's `NatpyDynOps` `eq` entry, casts to the class `__eq__` names as its
  parameter, `_ByteSeq`), and are unequal to any other runtime type. A statically unrelated
  operand (`b"a" == 5`) stays a compile error (operators-dunders.md §8).
- **`MutableSequence[int]`.** `bytearray` derives from both `_ByteSeq` and
  `_MutableSequence[int]`, with the abstract `__setitem__`/`__delitem__`/`insert`/`pop` declared
  overload-for-overload, so it is usable wherever a `MutableSequence[int]` is expected.

**Deviations.** `bytes` and `bytearray` have a `buffer_info()` method following `array.array.buffer_info`'s
signature, `-> tuple[int, int]` of `(address, length in bytes)`; CPython's bytes types have no such method (they
expose the buffer protocol, which NatPy does not implement). The address is that of the packed storage, so native
(`__emit_cpp__`) code can read it, or write through it for a `bytearray`, with no copy; it is valid only while the
object is alive and neither resized nor reallocated (any mutator that grows the buffer invalidates it), and it is `0`
for an empty buffer. Fixture: `tests/cases/bytes_buffer_info_native_only.py`. `int` is 64-bit, so `int.from_bytes`
of a value beyond `int64` raises `OverflowError`; `UnicodeDecodeError`/`UnicodeEncodeError` carry only CPython's
message text; `bytes % dict` (the `%(key)` form) is unsupported; `str(b, encoding)`, `memoryview`
and the buffer protocol are not implemented (`buffer_info()` above is the only address accessor). See
[05-stdlib/scope-triage.md](../05-stdlib/scope-triage.md).

## 9. `Iterable[T]`/`Sequence[T]`/`Mapping[K, V]` — real base classes

`typing.Iterable[T]`/`Iterator[T]`/`Sequence[T]`/`Mapping[K, V]`/
`Container[T]`/`Collection[T]`/`Reversible[T]`/`Sized` are ordinary,
pure-Python classes in `runtime/python/natpy_stdlib/builtins.py`.

`list[T]` genuinely inherits `Sequence[T]`; `dict[K, V]` genuinely inherits
`Mapping[K, V]`; `set[T]`/`frozenset[T]` genuinely inherit `Collection[T]`
(`Sized` + `Iterable[T]` + `Container[T]`, no `Sequence[T]` — sets have no
index-based `__getitem__`). This is a real, vtable-bearing relationship at the
generated-C++ level, so `isinstance(x, Sequence[int])`/`isinstance(x,
Mapping[str, int])`/`isinstance(x, Iterable[int])` against a real
`list`/`dict`/`set` value is a genuine NTI test
([runtime-type-info.md](../01-type-system/runtime-type-info.md)).

Each abstract method the base interface declares gets a concrete override on
the concrete class. For `list[T]`/`dict[K, V]`/`set[T]`, each override is a
thin delegate back to the class-body `__emit_cpp__` fast-path method, keeping
exactly one real implementation of each operation.

No additional vtable pointer is added — `object` already has a virtual
destructor, so `list`/`dict`/`set` are already polymorphic types. The vtable
serves only calls through an abstract-typed receiver (`Sequence[T]`,
`Mapping[K, V]`, ...). A call through the concrete, final container type
never consults it (§4a).

## 10. Container displays: element evaluation and PEP 448 unpacking

A `[...]`/`{...}`/`(...)`/`{k: v}` display builds a fresh container whose
element type comes, in order of precedence, from its use site (an annotation,
a parameter it is passed to — `[Circle(), *squares]` into a `list[Shape]`
builds a `list<Ref<Shape>>` directly), else from its own elements, joined.

**Joining the parts.** The elements of a display, the arms of a ternary, the
operands of `or`/`and`, the element of a comprehension and the arguments that
bind one type parameter join by one rule (`checker.cpp`'s `join_elements`,
`merge_parts`):

- A `None` makes the type of the others nullable, inside a tuple too: the
  `None` item of a tuple display leaves its slot *open*, and the slot of
  another part fills it in. `[("a", None), ("b", 1)]` is a
  `list[tuple[str, int | None]]`.
- An empty `[]`/`{}`/`set()` is open the same way and is built as the others:
  `{"a": [1], "b": []}` is a `dict[str, list[int]]`.
- Tuples of one length join slot by slot, tuples of different lengths as a
  `tuple[T, ...]` ([tuple.md §6](tuple.md)); a `range` next to another sequence
  is the `Sequence[int]` it converts into, and a fixed tuple next to another container the `tuple[T, ...]`:
  `[[1], (2, 3)]` is a `list[Sequence[int]]`. Where that leaves no generic class both are, the parts are `object`s.
- A container that is not itself a display keeps its type: `xs if c else [None]`
  with an `xs: list[int]` does not make `xs` a `list[int | None]`.
- Anything else joins as [tuple.md §4](tuple.md) says.

What is still open when a value needs its type (`v = ("a", None)`) is
`object | None` for a tuple's `None` slot and `_NoneType`
([generics.md §7a](../01-type-system/generics.md)) for a container of nothing
but `None`s. An empty display in the value of a new variable is an error at
that display (`x = {"a": []}`, `x = [[] for _ in xs]`): annotate the variable.
Where no variable takes it and no slot says more, what an empty display holds are `object`s: `for x in [y for y in []]`,
`for a, b in []`, `i in ([] if n else [])`. No type in the typed IR names a container without its type arguments.

**Retargeting to a slot is one rule** (`checker.cpp`'s `display_mismatch` /
`display_slot_mismatch`, applied by `retarget_container_literal`). Assignment,
call arguments, `return`/`yield`, parameter/field defaults and `@overload`
selection all ask the same question of a `[...]`/`{...}`/`{k: v}` display
against the expected type, purely from its already-typed elements: a list/set
display fits `list[T]`/`set[T]` (and `Iterable[T]`, plus `Sequence[T]` for a
list) when every element fits `T`; a dict display fits `dict[K, V]`/
`Mapping[K, V]` when every key fits `K` and every value fits `V`, independently.
A slot accepts what assignment accepts (`int`/`bool` into `float`, a subclass
into its base, anything into `object`, `None` into a nullable slot), so
`[1, 2]` fills `list[float]`, `{"a": 1}` a `dict[str, float]` and `{1: "x"}` a
`dict[float, str]`; the display is then built directly at the slot type (each
promoted element converted with an explicit cast). A nested display recurses
against the slot type (`list[dict[str, float]]`, `dict[str, list[float]]`) and
an empty display fits vacuously, taking the slot's type. A `*src`/`**src` entry
is not opaque: it contributes the element types iterating its source yields
(table below), so it fits exactly when those do. An element that does not fit
is a `incompatible type` diagnostic (or "no @overload ... accepts" during
overload selection), never a C++ error. Only a *display* retargets: a
non-display `list[int]` value stays invariant against `list[float]`.

**Evaluation.** Elements are evaluated left to right, exactly once, as in
CPython: a list/set/dict display lowers to a braced
`std::initializer_list<T>{...}` (a braced list is ordered on every C++
compiler) and a tuple display to a braced `std::tuple{...}` (tuple.md §2). A
dict display's repeated key ends up with its last value
(`{"a": 1, "a": 3}["a"] == 3`) — `dict`'s initializer-list constructor
inserts each entry in order with `insert_or_assign`.

**`self` as an element.** A bare `self`/`cls` inside a method lowers to the
raw receiver pointer, which only serves as a `->` receiver. Wherever it is
*stored* as a value — a display element, dict key or value, tuple slot,
comprehension element, ternary/`and`/`or` arm, lambda result, an `in`
needle, a plain assignment — it is adopted into a real `Ref<T>`
(`natpy_self_ref(this)`, memory-model.md) on a reference class, dereferenced
(`*this`) on a `@value_type`, and boxed when the slot is `object`
(`emit_source.cpp`'s `emit_stored_value_expr`).

**PEP 448 unpacking.** `*src` may appear any number of times, at any
position, in a list, set or tuple display, and `**src` in a dict display:

| Source `src` | What `*src` contributes |
|---|---|
| `list[T]`, `set[T]`, `frozenset[T]`, `tuple[T, ...]`, `str`, `bytes`, a generator | each element (`T`, a length-1 `str`, an `int`) |
| `dict[K, V]` / any `Mapping[K, V]` | its keys |
| fixed `tuple[T0, ..., Tn]` | each slot, unrolled statically (`std::get<I>`) |
| `range` | each `int` |
| any other `Iterable[T]` / `Iterator[T]` (a user class included) | each element, through `__iter__`/`__next__` |

`**src` accepts any `dict[K, V]` or `Mapping[K, V]` (a concrete `dict` is
copied straight off its storage, any other mapping through `keys()` +
`__getitem__`, CPython's own protocol); a later entry overwrites an earlier
equal key. A display with an unpacking entry has a length only known at run
time, so it is built up in source order by statements ahead of the expression
([control-flow.md §5](../03-semantics/control-flow.md), "Statements ahead of an expression"; `append`/`add`/`setitem`
per element); each element is converted into the
container's element type by direct-list-initialization
(`NatPy::rt::natpy_display_elem<T>`), so a narrowing conversion stays the
compile error it is in an ordinary display. A tuple display stays
fixed-shape when every unpacked source is a fixed-shape tuple
(`(0, *t)` with `t: tuple[int, str]` is `tuple[int, int, str]`, built with
`std::tuple_cat`); otherwise it is a `tuple[T, ...]` (tuple.md §6).

Rejected at compile time, never emitted with a guessed type: `*src`/`**src`
over a possibly-`None` value (narrow it first — CPython raises `TypeError`),
`*src` over a value with no known element type, `**src` over a non-mapping,
and a `*` entry or a variable in `isinstance()`'s class tuple (each class must
be named statically).

## Open design questions

- `array[T]`'s static type does not carry its typecode, so `array('i') + array('h')` is a runtime
  `TypeError` where a typecode-indexed type (`array[int, 'i']`) could reject it at compile time.

## See also

- [strings.md](strings.md) — `str` as a reference type and dict key; the
  core-primitives-vs-stdlib-methods split this document's §7 follows for
  `set`/`frozenset`.
- [tuple.md](tuple.md) — `tuple`'s core backing, on the same
  runtime-library footing as `list`/`dict`/`set`/`frozenset`.
- [exceptions.md](exceptions.md) — `KeyError` / `IndexError`.
- [operators-dunders.md](../03-semantics/operators-dunders.md) —
  `__getitem__` / `__setitem__` glue operators for custom reference types.
- [control-flow.md](../03-semantics/control-flow.md) — iteration via range-based
  `for`.
- [../05-stdlib/tuple.md](../05-stdlib/tuple.md) — `tuple`'s stdlib-layer
  methods (`count`/`index`) built on [tuple.md](tuple.md)'s core.
