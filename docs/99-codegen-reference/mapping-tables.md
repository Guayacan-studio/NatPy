# Codegen Reference — Mapping Tables

> Consolidated quick-reference tables for the most common Python → C++
> transforms NatPy performs. Each row links to the document with full detail.

This is a lookup index, not a normative spec — the documents under
`01-type-system/`, `02-runtime-library/`, and `03-semantics/` are authoritative.

## 1. Type → C++ type

| NatPy type | Generated C++ type | Category | Notes |
|---|---|---|---|
| `int` | `int64_t` (`Int_t`) | value | 64-bit stack integer. |
| `float` | `double` (`Float_t`) | value | C++ double. |
| `bool` | `bool` | value | — |
| `T \| None` (T primitive/value) | `std::optional<T>` | value | No heap; `None` → `std::nullopt`. |
| `str` | `Ref<NatPy::builtins::str>` | reference | Immutable; 8-byte handle. Real stdlib-compiled class (`natpy_stdlib/builtins.py`) wrapping a `StringStorage` storage field. |
| `str \| None` | `NullableRef<NatPy::builtins::str>` | reference | — |
| `object` | `object` | reference | Root of every reference type; intrusive refcount. |
| `class C` / `@dataclass` | `class C : public object` via `Ref<C>` | reference | Intrusive refcount; inherits `object`. |
| `def __init__(self, ...)` | `void __init__(...)` — a plain non-virtual method, plus a compiler-generated trivial `C()` | reference | Not the C++ constructor: the trivial one only builds storage. See [01-type-system/classes-inheritance.md §4a](../01-type-system/classes-inheritance.md). |
| `C(args)` | `NatPy::rt::natpy_make_init<C>(args)` | reference | Allocate empty, then run `__init__`, as one expression. A `@dataclass` with no hand-written `__init__` stays `natpy_make_ref<C>(args)`, unless it has a `__post_init__` or an `init=False` field (dataclasses.md §6a). |
| `super().__init__(args)` | `Base::__init__(args)`, emitted in place | reference | Any position: inside a branch, inside a loop, more than once. A root class's reaches `object.__init__` and is dropped. |
| value type `T` boxed to `object` | `Ref<Boxed<T>>` (decays to `Ref<object>`) | reference | Boxing wrapper; see value-vs-reference.md §6. |
| `class C \| None` | `NullableRef<C>` | reference | — |
| `@value_type` dataclass | `struct C` | value | Flat, standard-layout, no vtable. |
| `list[T]` | `Ref<ListCollection<T>>` (`List<T>`) | reference | `std::vector<T>` backend. |
| `dict[K, V]` | `Ref<DictCollection<K, V>>` | reference | `std::unordered_map<K, V, PythonHasher, PythonEquator>`. |
| `tuple[T0, ..., Tn]` | `std::tuple<T0, ..., Tn>` | value | One instantiation per distinct shape, codegen-synthesized like `@value_type`. Core (backing, equality, hashing, sequence primitives) is a runtime-library primitive: see [02-runtime-library/tuple.md](../02-runtime-library/tuple.md); methods (`count`/`index`) are stdlib-layer: see [05-stdlib/tuple.md](../05-stdlib/tuple.md). |
| `OrderedDict[K, V]` | stdlib Python: `dict[K,V]` + `list[K]` | reference | Insertion-order preserved via a key-tracking list, not a bespoke C++ layout. |
| `set[T]` | `std::unordered_set<T, PythonHasher, PythonEquator>` | reference | Core ops (`add`/`discard`/`remove`/`in`/`len`/iteration/`clear`/`copy`): see [02-runtime-library/collections.md §7](../02-runtime-library/collections.md). Set-algebra methods (`union`/`intersection`/`difference`/`symmetric_difference`/`isdisjoint`/`issubset`/`issuperset`, `\| & - ^`) are stdlib Python. |
| `frozenset[T]` | `std::unordered_set<T, PythonHasher, PythonEquator>` (read-only) | reference | Same real backing as `set[T]`, for consistency; hashable via combined element hashes. See [02-runtime-library/collections.md §7](../02-runtime-library/collections.md). |
| `type X = <value>` (PEP 695) | *(no C++ type — erased)* | n/a | Pure compile-time substitution: every annotation naming `X` resolves through to `<value>`'s own mapping. See [03-semantics/type-aliases.md](../03-semantics/type-aliases.md). |
| `class Box[T]:` (PEP 695) | `template <typename T> class Box : ...` | same as non-generic `Box` | Real C++ class template, one body written once (`@value_type` -> `template <typename T> struct Box`). `Box[int]` -> `Box<int64_t>`; `Ref<Box<T>>`/`natpy_make_ref<Box<T>>(...)` compose with no new smart-pointer mechanism. See [01-type-system/generics.md](../01-type-system/generics.md). |
| `def f[T](...): ...` (PEP 695) | `template <typename T> Ret f(...) { ... }` | n/a | Real C++ function template, header-only (like every generic definition — C++ templates can't split across `.h`/`.cpp`). See [01-type-system/generics.md](../01-type-system/generics.md). |
| `def f[T](...)` called | `f<int64_t>(...)` | n/a | The checker's own inferred type arguments are always spelled out, so C++ never re-deduces what the checker decided (generics.md §5). |
| `class P(Protocol)` as a bound (`[T: P]`) | `template <typename T> requires requires(const T& a, const T& b) { { a < b }; } ...` | n/a | Structural: the type argument merely has the members. NatPy checks conformance at each binding site; the requires-expression is a backstop over the operator-shaped members (generics.md §3). A Protocol emits no instantiable class. |
| `x: Final[T] = v` (local or module var) | `const` + `T`'s own mapping (e.g. `const int64_t x`, `const Ref<C> x`) | same as `T` | Write-once, enforced at compile time. `Final` locks the handle for a reference type, not the pointee. Requires an initializer at the declaration; bare unsubscripted `Final` is a compile error. See [03-semantics/modules.md §8](../03-semantics/modules.md). |
| `X: Final = <constant>` / `X: Final = (<constant tuple>)` / `N: Final = len(<Final tuple>)` (module var, int/float/bool or fixed tuple of them) | `inline constexpr T X = ...;` in the header (tuples with explicit element types, `std::tuple<double, double>{...}`); nothing in the `.cpp` | same as `T` | No lazy init, no placement-new; `len` of a `Final` tuple folds to `INT64_C(n)`; a tuple whose slots share one type also gets `inline constexpr std::array<E, N> X__natpy_arr{...}`, which a runtime `X[i]` reads (`X__natpy_arr[natpy_normalize_and_check_index(i, N, ...)]`, check dropped for an un-rebound `for i in range(len(X))` index). See [03-semantics/modules.md §6.4a](../03-semantics/modules.md). |
| `x: Final[T]` (class field) | *(no `const` — plain `T`)* | same as `T` | Sema-only write-once/`__init__`-only enforcement; the emitted field is ordinary and mutable. See [01-type-system/classes-inheritance.md §5a-i](../01-type-system/classes-inheritance.md). |

See: [memory-model.md](../01-type-system/memory-model.md),
[value-vs-reference.md](../01-type-system/value-vs-reference.md),
[strings.md](../02-runtime-library/strings.md),
[collections.md](../02-runtime-library/collections.md),
[02-runtime-library/tuple.md](../02-runtime-library/tuple.md).

### C++ primitive escape-hatch types (`cython.*`)

These mirror Cython's `cython.*`/`cython.libcpp` cimport namespace and map
straight to raw C++ — no wrapper, no boxing. Full spec, method surfaces, and
conversion matrix: [01-type-system/primitives.md](../01-type-system/primitives.md).

| NatPy type | Generated C++ type | Notes |
|---|---|---|
| `cython.short` | `short` | raw primitive; C++ semantics |
| `cython.int` | `int` | raw primitive |
| `cython.float` | `float` | raw primitive |
| `cython.double` | `double` | raw primitive |
| `cython.bint` | `bool` | raw primitive |
| `cython.long` | `long` | raw primitive |
| `cython.longlong` | `long long` | raw primitive |
| `cython.ulong` | `unsigned long` | raw primitive |
| `cython.ulonglong` | `unsigned long long` | raw primitive |
| `cython.char` | `char` | raw primitive |
| `cython.void` | `void` | return-position type |
| `cython.size_t` | `size_t` | raw primitive |
| `cython.pointer[T]` | `T*` | only `+`/`-` with integers; `pointer[T] - pointer[T]` → `size_t` |
| `cython.libcpp.vector[T]` | `std::vector<T>` | `push_back`/`pop_back`/`size`/`capacity`/`reserve`/`clear`, `v[i]`, `begin`/`end` |
| `cython.libcpp.vector_iterator[T]` | `std::vector<T>::iterator` | `it + i` |
| `cython.libcpp.unordered_map[K, V]` | `std::unordered_map<K, V>` | `insert`/`erase`/`find`/`size`/`clear`, `m[k]` / `m[k] = v` |
| `cython.libcpp.unordered_map_iterator[K, V]` | `std::unordered_map<K, V>::iterator` | `it->first` / `it->second`, `it + i` |
| `cython.libcpp.unordered_set[K]` | `std::unordered_set<K>` | `insert`/`erase`/`size`/`count`/`clear`, `begin`/`end` |
| `cython.libcpp.unordered_set_iterator[K]` | `std::unordered_set<K>::iterator` | `it + i` |

Arithmetic on native scalars ([primitives.md §2.1](../01-type-system/primitives.md)):

| Python | C++ | Note |
|---|---|---|
| `f32 * 2.0 + 1` | `((f32 * 2.0f) + 1.0f)` | a literal adopts the native partner's type |
| `x: cython.float = 0.1` | `float x = 0.1f;` | literal into a native float slot |
| `f32 * d` (`d: float`) | `(f32 * d)` → `double` | a Python float variable promotes |
| `f32 / g32` | `(static_cast<float>(f32) / g32)` | IEEE, no `ZeroDivisionError` |
| `f32 % g32`, `f32 // g32` | `natpy_native_fmod<float>(...)`, `natpy_native_ffloordiv<float>(...)` | Python signs, computed in `float` |
| `f32 ** 2` | `std::pow(static_cast<float>(f32), static_cast<float>(2.0f))` | |
| `abs(f32)` | `natpy_native_abs(f32)` | keeps the type |
| `math.sqrt(f32)` | `NatPy::math::sqrt(float)` | the float32 `@overload` |
| `i32 + j32` (signed native) | `natpy_native_wrap_add<int32_t>(i32, j32)` | wraps on overflow (§2.6) |
| `i32 << n` | `natpy_native_shl<int32_t>(i32, n)` | negative count raises, full-width shift is 0 |
| `i32 < u32` | `std::cmp_less(i32, u32)` | different signedness compares by value |
| `i32 / 2` | `natpy_truediv(double, double)` | integer `/` is a Python `float` |
| `xs[u32]` | `xs->getitem(natpy_native_index(u32))` | |


| Native function | C++ | Notes |
|---|---|---|
| `cython.sizeof(T)` / `cython.sizeof(x)` | `sizeof(T)` / `sizeof(<x's type>)` | a class argument means the class, not `type[T]` |
| `cython.offsetof(T, "f")` | `[]() { using A = T; return static_cast<size_t>(offsetof(A, f)); }()` | `T` a concrete standard-layout `@value_type`; `f` a literal field name |
| `int(n)` / `float(n)`, `n` a `cython.*` scalar | `natpy_int_from_native(n)` / `static_cast<double>(n)` | explicit conversion; `OverflowError` past `int64` |
| `xs.buffer_info()`, `xs: list[T]` | `(natpy_list_buffer_address(_storage), len)` | contiguous elements; `list[bool]` raises `TypeError` |
| `dataclasses.replace(x, f=v)` | `C(x.a, v, ...)`, or an IIFE binding `x` once and each override in source order | `natpy_make_ref<C>(...)` (`natpy_make_init<C>(...)` with a `__post_init__`) for a reference dataclass |

## 2. Argument passing strategy

| Argument category | User syntax | Generated C++ parameter | Performance |
|---|---|---|---|
| Primitives | `x: int` | `int64_t x` | Passed in CPU registers. |
| Standard reference types | `obj: MyClass` | `Ref<MyClass> obj` | 8-byte handle; bumps atomic refcount. |
| Nullable reference types | `obj: MyClass \| None` | `NullableRef<MyClass> obj` | 8-byte handle, may be null. |
| Borrowed reference parameter | `obj: MyClass` (free fn or `@staticmethod`, only read) | `MyClass* obj` | Non-owning; caller passes `handle.get()` / `&x` / `this`, **no +1/−1**. Chosen by the S5.5 ownership analysis ([refcount-elision.md](../04-compiler-internals/refcount-elision.md)); `-fno-refcount-opt` disables it. |
| `@value_type` dataclasses | `token: UserToken` | `const UserToken& token` | Zero-copy const reference, whatever the size. |
| Fixed tuples | `t: tuple[float, float, float]` | `const std::tuple<double, double, double>& t` | Zero-copy const reference, whatever the size. |
| Fixed tuple / `@value_type` of a generator, or of an override of a generic base's `T` slot | `b: Body` | `Body b` | By value: a generator's frame outlives the call; the base's `T v` is by value. |
| A `const T&` parameter the body reassigns or writes through | `t = (...)`, `p.x = v` | `T t__reassigned = t;` on entry | The callee's own copy; the signature does not change. |
| A `const T&` argument the call could change (module variable, field, container element) | `f(G)`, `f(self.b)`, `f(xs[0])`, `a + G`, `a[k] = self.v`, `o.p = o.q`, `G in a` | `f(NatPy::rt::natpy_copy(G))`, `operator+(a, NatPy::rt::natpy_copy(G))` | The caller's copy, on a call and on every operator that reaches a user dunder; a local or a prvalue is passed as is. |
| Nullable value types | `x: int \| None` | `std::optional<int64_t> x` | Passed natively on the stack. |

The aggregate rows (fixed tuples and `@value_type`s, the size never matters) are
[value-vs-reference.md §4a](../01-type-system/value-vs-reference.md).

Defaulted parameters and call-site argument binding (positional + keyword) are
covered separately in [§9 below](#9-function-calls-reference); see
[functions-and-calls.md](../03-semantics/functions-and-calls.md).

See: [value-vs-reference.md](../01-type-system/value-vs-reference.md).

## 3. Dunder → C++ operator

| Python dunder | C++ operator overload | Kind | Notes |
|---|---|---|---|
| `__eq__(self, other)` | `bool operator==(const T& other)` | Binary comparison | auto for an `eq=True` dataclass, reference or value (classes-inheritance.md §5a); deleted for an `eq=False` value type. |
| `__ne__` | `bool operator!=` | Binary comparison | derived from `==`. |
| `__lt__` | `bool operator<(const T& other)` | Binary comparison | — |
| `__gt__` | `bool operator>(const T& other)` | Binary comparison | — |
| `__le__` / `__ge__` | `operator<=` / `operator>=` | Binary comparison | auto for `@dataclass(order=True)` with `__lt__`/`__gt__` (classes-inheritance.md §5a). |
| `__add__` | `T operator+(const T& other)` | Binary arithmetic | value: member; ref: unrenamed member (`__add__`) + glue. |
| `__sub__` / `__mul__` / `__truediv__` / `__floordiv__` | `operator-` / `*` / `/` / `//` | Binary arithmetic | — |
| `__radd__` / `__rmul__` | global `operator+(lhs, const T& rhs)` | Reflected | Flipped-arg global/friend function; same shape for `__rand__`/`__ror__`/`__rxor__`/`__rlshift__`/`__rrshift__`. |
| `__and__` / `__or__` / `__xor__` / `__lshift__` / `__rshift__` | `operator&` / `\|` / `^` / `<<` / `>>` | Binary bitwise | Same value/ref split as `__add__`. |
| `__neg__(self)` | `T operator-()` | Unary arithmetic | — |
| `__pos__(self)` | `T operator+()` | Unary arithmetic | — |
| `__invert__(self)` | `T operator~()` | Unary bitwise | — |
| `__abs__(self)` | plain method (`__abs__`), no operator token | Unary arithmetic | Dispatched by name from the `abs()` builtin, like `__len__` below. |
| `__matmul__` | *(not supported)* | n/a | No C++ `@` token; no array/matrix stdlib type yet. |
| `__iadd__` / `__imul__` / full in-place family | in-place OR assignment fallback `x = x + y` | Augmented | Fallback is the default. **Compile-time error if declared on an immutable type** (`int`/`float`/`bool`/`str`/`tuple`/frozen value type). |
| `__getitem__` | member `operator[]` (value) / unrenamed `__getitem__` (ref) | Subscript | ref: lowered to `obj->__getitem__(i)` — no non-member `operator[]` (C++ forbids it). |
| `__setitem__` | unrenamed `__setitem__` | Subscript | called directly, `.` on a value type. An element store on a `list`/`dict`/`bytearray`/`array.array` receiver (final classes) is the native non-virtual `setitem(key, value)`; a slice store on `bytearray`/`array.array` keeps `->__setitem__`. |
| `__hash__` | `PythonHasher` specialization | Hashing | identity for refs unless overridden; content for value/str. |
| `__len__` | `size_t len() const noexcept` (builtins), `__len__()` (generic dispatch) | Length | Compiler-known builtin types (`list`/`dict`/`set`/`str`/`range`/...) get a direct, non-virtual per-type lowering; any other class dispatches generically to its own `__len__` — see dunder-methods.md §7. |
| `__contains__` (`in`/`not in`) | per-container lowering (builtins), `__contains__()` (generic dispatch) | Membership | `set`/`frozenset` (`contains`), `dict` (key-presence lookup), `str` (UTF-8 byte-substring search), `list` (linear `PythonEquator` scan) — see operators-dunders.md §5b for the full per-type table. Same builtin-fast-path / generic-dispatch split as `__len__` — see dunder-methods.md §7. |
| `__bool__` | virtual/direct stringification-style hook, returns `bool` | Truthiness | `if`/`while`/`bool()`; else `__len__() != 0` if declared, else `true` for a non-null reference. See dunder-methods.md §3. |

See: [operators-dunders.md](../03-semantics/operators-dunders.md),
[collections.md](../02-runtime-library/collections.md),
[03-semantics/dunder-methods.md](../03-semantics/dunder-methods.md) — the
full dunder-method specification, including the ones this table doesn't
cover (construction, iteration, context managers, descriptors) and what's
excluded from the language.

## 4. Arithmetic transforms

| User source | Transpiled C++ | Result type |
|---|---|---|
| `a / b`  (float division) | `NatPy::rt::natpy_truediv(static_cast<double>(a), static_cast<double>(b))` | `double` |
| `a // b` (floor division) | `NatPy::rt::natpy_ifloordiv(a, b)` / `natpy_ffloordiv(a, b)` (either `float`) | `int64_t` / `double` |
| `a % b` (floor-based modulo) | `NatPy::rt::natpy_imod(a, b)` / `natpy_fmod(a, b)` (either `float`) | `int64_t` / `double` |
| `a ** b` | `NatPy::rt::natpy_int_pow(a, b)` (`natpy_int_power<2>(a)` for `a ** 2`, and for 3) / `natpy_float_pow(a, b)` (either `float`) | `int64_t` / `double` |
| `a + b`, `a - b`, `a * b`, `-a` (all `int`) | `a + b`, ... where what the operands can hold bounds the result to 64 bits ([operator-ir.md §4](../04-compiler-internals/operator-ir.md#4-what-an-int-can-hold)), else `NatPy::rt::natpy_iadd(a, b)`, `natpy_isub`, `natpy_imul`, `natpy_ineg`: wrap past 64 bits, never undefined behavior | `int64_t` |
| the same on `float` | `a + b`, `a - b`, `a * b`, `-a` | `double` |
| `divmod(a, b)` (both `int`) | `NatPy::rt::natpy_idivmod(a, b)` | `std::tuple<int64_t, int64_t>` |
| `divmod(a, b)` (either `float`) | `NatPy::rt::natpy_fdivmod(a, b)` | `std::tuple<double, double>` |
| `divmod(a, b)` (a class operand) | `a.__divmod__(b)` / `b.__rdivmod__(a)` (`->` for a reference type) | the dunder's declared return type |

Bare C++ `%` follows the sign of the *dividend*; Python's `%` follows the
sign of the *divisor* — the `a % b` rows above are the standard C-to-Python
sign correction, not a bare `%` passthrough; it is a runtime function, so `a` and `b` are evaluated once.

See: [operators-dunders.md §5](../03-semantics/operators-dunders.md), [§5a](../03-semantics/operators-dunders.md#5a-exponentiation-).

## 5. Collections reference

| Feature | Emitted C++ | Where |
|---|---|---|
| `list[T].append(x)` | `storage.push_back(x)` | collections.md |
| `list[T][i]` | `getitem(i)` → `natpy_normalize_and_check_index` then `storage[safe_idx]` | collections.md §3 |
| `list[T][i] = x` | `setitem(i, x)` | collections.md §3 |
| negative index | `i + length` (if `i < 0`), then bounds check (throws `IndexError`) | collections.md §3 |
| `list[T][a:b]` / `[a:b:c]` | `getitem(Slice{...})` → `natpy_normalize_slice` → new `ListCollection` (shallow copy) | collections.md §4 |
| `slice(a, b, c)` / a `slice`-typed value | `builtins::slice` (`@value_type`, three `std::optional<int64_t>`), convertible to `Slice` | collections.md §4 |
| `A \| B` (a parameter's union, no `None` member) | not a runtime type at all — cartesian-expanded into one C++ overload per arm at compile time; each arm's own ordinary storage type (`Ref<A>`, `Ref<B>`, ...), no shared representation | unions.md |
| `A \| B \| None` (a parameter's union) | each expansion's arm nullable-lifted (`NullableRef<A>`, `NullableRef<B>`, ...) | unions.md |
| `list[T][a:b] = other` | `setitem(Slice{...}, other)` (erase+insert for step 1; scatter for step≠1) | collections.md §4 |
| `list[T][::-1]` | `getitem(Slice{nullopt, nullopt, -1})` | collections.md §4 |
| `for x in list` | range-based `for (T x : list)` via global `begin/end` | control-flow.md §1 |
| `for b in data` (`bytes` / `bytearray`) | `for (const uint8_t __b : data->natpy_storage())` / an index loop over `natpy_cdata()` and the live length | control-flow.md §1 |
| `for k, (a, *b) in xs` | §1's own iteration path, per-item var renamed `__item<N>`, unpacked into the (nested/starred) target at the top of the body like `target = __item<N>`: `std::get<i>` for a fixed tuple, runtime-length-checked `getitem` for a sequence, a fresh list for a star | control-flow.md §1b, tuple.md §4a |
| `for i in range(a, b, k)`, `k` a non-zero integer literal (or omitted) | `for (int64_t i = a, __rstop = b; i < __rstop; i += k)` (`>` when `k < 0`; a literal `b` stays in place); any other step keeps `step > 0 ? i < b : i > b` | control-flow.md §1 |
| `for x in [a, b]`; `sum([a, b])`, `min`, `max`, `any`, `all` | `for (T& x : std::array<T, 2>{a, b})`; `natpy_sum_of(std::array<T, 2>{a, b})`, `natpy_best_of`, `natpy_one_is` | control-flow.md §4a |
| `for x in some_tuple` | `for (T& x : natpy_tuple_items<T>(t))`, `T` the slots' join | tuple.md §4 |
| `x in t` / `len(t)` / `t[i]` (runtime `i`) on a fixed tuple | `natpy_tuple_contains(t, x)` / `natpy_tuple_len(t)` / `natpy_tuple_getitem<T>(t, i)`; with `i` proven in `[0, len(t))` by refcount elision, `natpy_tuple_slot<E>(t, i)` (homogeneous, by reference) or `natpy_tuple_getitem_unchecked<T>(t, i)` | tuple.md §4, refcount-elision.md Phase 3d |
| `dict[k]` | `getitem(k)` → `find`, else throw `KeyError` | collections.md §6 |
| `hash` of value/str/ref | `PythonHasher`: content for value/str, address for ref | collections.md §6 |
| `id(x)` of a reference | `NatPy::rt::natpy_id(x)`: the address of the `object` base subobject, an `int` | 05-stdlib/builtins.md §4 |
| `==` of value/str/ref keys | `PythonEquator`: content for value/str, address for ref | collections.md §6 |

See: [collections.md](../02-runtime-library/collections.md).

## 6. Exceptions reference

| NatPy exception | C++ type | Raised by |
|---|---|---|
| `Exception` | `Exception : virtual object` | user-raised base, raised through the `NatpyThrown` carrier |
| `LookupError` | `LookupError` | unknown codec or error handler; base of `KeyError`/`IndexError` |
| `KeyError` | `KeyError` | missing dict key |
| `TypeError` | `TypeError` | wrong-type operations the checker cannot see (dynamic dunders, foreign `std::bad_cast`, ...) |
| `IndexError` | `IndexError` | out-of-bounds sequence access |
| `ValueError` | `ValueError` | invalid slice step, size mismatch slice assign; `typing.cast(T, o)` / `natpy_unbox<T>(o)` on an object that is not a `Boxed<T>` (`cast: object is not a <T>`), a failed `natpy_downcast_ref` (`Invalid cast from <class> to <target>`) |
| `AssertionError` | `AssertionError` | failed `assert` |
| `NullPointerException` | `NullPointerException` | unwrap of `None`, comparing `None` handle |

All eight are real `Exception` subclasses (02-runtime-library/exceptions.md)
-- no bare std:: exception type stands in for any of them. Every other
standard exception (`ArithmeticError`, `ZeroDivisionError`, `AttributeError`,
`RuntimeError`, ...) is self-hosted `natpy_stdlib/builtins.py` Python
inheriting one of these; see 05-stdlib/builtins.md §2.

`raise E(...)` → `NatPy::rt::natpy_raise(...)` (a builtin exception takes the out-of-line
`natpy_raise_new` / `natpy_raise_built` / `natpy_raise_from` forms, see the table below), which throws the `NatpyThrown` carrier and chains the handled
exception as `__context__`. `try` / `except` → `try { ... } catch (NatpyThrown&) { excN = carrier's } catch (...) {
excN = natpy_translate_foreign(); }` (a foreign C++ exception becomes the NatPy one CPython would raise, exceptions.md
§7), then the handlers as NTI tests in source order inside a `NatpyHandlingScope`. See:
[exceptions.md](../02-runtime-library/exceptions.md).

| Python | C++ |
|---|---|
| `try: ... finally: F` | `{ std::exception_ptr __natpy_fin_excN; try { ... } catch (...) { __natpy_fin_excN = std::current_exception(); } F; if (__natpy_fin_excN) std::rethrow_exception(__natpy_fin_excN); }` |
| `return v` / `break` / `continue` through a `finally` | `__natpy_ret.emplace(v); __natpy_fin_jumpN = k; goto __natpy_fin_labelN;` then an `if (__natpy_fin_jumpN == k)` chain after `F` |
| function with a `return` crossing a `finally` | `NatPy::rt::ReturnSlot<R> __natpy_ret;` at the top of the body |
| `except E as e:` | `if (natpy_isa<E>(excN.get())) { auto e = natpy_caught<E>(excN); ... }` |
| `except (A, B) as e:` | `if (natpy_isa<A>(...) \|\| natpy_isa<B>(...)) { Ref<Common> e = ...; ... }` -- one body |
| `except Exception:` / bare `except:` | `{ ... }` -- matches everything, ends the chain |
| no handler matches | `else { natpy_reraise(excN); }` -- the same object |
| bare `raise` in a handler | `natpy_reraise(excN)` (`natpy_reraise(excN, signalN)` in a generator's bare `except:`) |
| bare `raise` outside any handler of the function | `natpy_reraise` of `natpy_handled_exception()`, else `RuntimeError` |
| `raise E(...)` / `assert c, m`, `E` a builtin-ctor exception, every argument a name or literal | `natpy_raise_new<E>(a, b)` -- out of line (`NATPY_RT_COLD_NOINLINE`, `[[noreturn]]`) |
| the same with a concatenated / formatted / call argument, or a `*spread` | `natpy_raise_built<E>([&]() { return natpy_exception_args(...); })` -- the arguments are built inside the cold function |
| `raise E(...) from Y`, `E` a builtin-ctor exception | `natpy_raise_from<E>([&]() { return natpy_exception_args(...); }, [&]() { return Y; })` -- builds `E`, then evaluates `Y`, sets `cause` and `suppress_context`, raises |
| `raise X from Y`, other `X` (user `__init__`, a variable) | `{ auto __exc = X; __exc->cause = Y; __exc->suppress_context = true; natpy_raise(std::move(__exc)); }` |
| bare `raise` in `finally` | `if (exc) std::rethrow_exception(exc); else <enclosing context>` |
| `yield`/`yield from` in an `except:`/`finally:` body (generator) | compile error -- rejected at check time (control-flow.md §3a) |
| `yield` in the `try:` body of a `finally` / bare-`except:` try | `co_yield NatPy::rt::natpy_protected_yield(e)` (resumed with `GeneratorExitSignal` on close) |

### `async` / `await` ([async.md](../03-semantics/async.md))

| Python | C++ |
|---|---|
| `async def f(x: int) -> T` | `Ref<_Coroutine<T>> f(int64_t x)`, which makes the object, and `CoroutineImpl<T> __natpy_coro_f(CoroStart, int64_t x)`, the body |
| `async def g() -> AsyncIterator[T]` with a `yield` | the same with `_AsyncGenerator<T>` and `AsyncGeneratorImpl<T>` |
| `return e` / `yield e` in one | `co_return e;` / `co_yield e;` |
| `await f(x)` | `(co_await __natpy_coro_f(CoroStart::Now, x))`; `o.m(x)` on a receiver that outlives it: `CoroStart::NowBorrowed` |
| `await c`, any other awaitable | `(co_await c->__natpy_coro___await__(CoroStart::Now))`, `co_await` of the coroutine that a `_Coroutine<T>` holds |
| `async with E as x:` | the `with` of `__aenter__` / `__aexit__`, each awaited |
| `async for x in E:` | `while (co_await it->...) { ... }` over `_natpy_next()` of an async generator, or `__anext__` through `_Pulled` |
| `asyncio.gather(a, b)` | `gather(...)` for one result type, `_gather2(...)` for several |

## 7. Modules reference

| User source | Transpiled C++ |
|---|---|
| `import a.b.c` | `#include "a/b/c.h"` (symbols referenced as `NatPy::a::b::c::*`) |
| `from a.b.c import S` | `#include "a/b/c.h"` + `using S = NatPy::a::b::c::S;` |
| `import root_mod` (no dots) | `#include "root_mod/__init__.h"` (modules.md §1's root-level exception) |
| `if FLAG:` / `elif` / `else` import block (FLAG an imported int/bool `Final` literal) | only the compile-time-selected arm's `#include` + `using`; untaken arms emit nothing (modules.md §9) |
| `@staticmethod def f(): ...` | `static R f() { ... }` (class member, inside `namespace NatPy::<module>`) |
| `@classmethod def f(cls): ...` | `static R f() { ... }` (cls dropped; inside the module namespace) |

Namespace/emit rules (see [modules.md](../03-semantics/modules.md)):

- Each module's `.h` / `.cpp` wrap all declarations in `namespace NatPy::<module> { ... }`.
- `import` emits only the `#include`; `from ... import` adds a per-symbol `using S = NatPy::...::S;`.
- The compiler never emits a bare `using namespace NatPy::...` (avoids pulling whole modules in).

Validation rules (see [modules.md](../03-semantics/modules.md)):

- Value-type inheritance only permits another value-type parent.
- Method override on value types is rejected.
- Static-method override across class spaces is rejected.

### Reserved-identifier mangling

A Python-visible name that happens to spell a **reserved C++ keyword**
(`default`, `new`, `template`, `this`, `explicit`, `virtual`, ...), a
**keyword, builtin or predefined macro a supported compiler claims** (MSVC's
`__try`/`__leave` and their single-underscore aliases `_try`/`_leave`/
`_except`/`_finally`/`_asm`, `__declspec`, `__int64`; GNU `__attribute__`,
`__typeof__`; C's `_Bool`/`_Atomic`/`_Pragma`; `__FILE__`, `__func__`, ...), a
**C type name emitted code spells** (`int64_t`, `uint8_t`, `size_t`, ...) or a
**macro of the prelude** every generated translation unit includes (`stdin`,
`errno`, `SEEK_SET`, `M_PI`, `SIGINT`, `ENOENT`, `INT64_C`, `alloca`, ...) is emitted with a deterministic `_npy7` suffix — the single
scheme, applied by `cpp_safe_identifier` (`src/codegen/type_mapping.cpp`)
symmetrically at every declaration and every reference: module variable,
class field, method / free-function name, parameter, and local. The
Python-visible name is untouched (`sys.stdout` stays `sys.stdout`, and
resolves to `NatPy::sys::stdout_npy7`). The mangler is idempotent and a
no-op on NatPy-internal names (`__main__`, `self`, `cls`, dunders — none of
which are in any of the sets). Names in none of these sets
pass through verbatim (e.g. `type` is left alone — a member /
parameter / local named `type` is fine; the per-class nested
type-descriptor it would otherwise clash with is emitted as `type_npy7`,
`src/codegen/emit_header.cpp`).

The compiler-claimed set is curated, not the blanket "`__x` or `_X`" rule
of the C++ standard's reserved identifiers: the stdlib's own `_Iterable`-
style class names are spelled that way in hand-written runtime C++, so
renaming every reserved-looking name would break them. The list grows when a
supported compiler is found to claim another spelling.

The macros are a generated table, `src/codegen/reserved_macros.inc`: the union
of what each supported toolchain defines (macOS, iOS, LLVM-mingw, glibc and
libstdc++, Emscripten), so a name is renamed on every host or on none and emitted C++ does
not depend on the machine it was emitted on. `tools/gen_reserved_macros.py --
<compiler>` adds a toolchain's macros, and
`tests/harness/test_reserved_macros_e2e.py` fails when the host's prelude has
one the table lacks. The names starting with `_LIBCPP_`, `__libcpp_`, `_GLIBCXX_`,
`__glibcxx_` or `MAC_OS_` are all renamed. A class or a type parameter with any of these names is
rejected instead ([classes-inheritance.md §2](../01-type-system/classes-inheritance.md)).
A `cython.int64_t` annotation is a type, not a name, and is not affected.

## 8. Memory / reference-counting reference

| Construct | Role |
|---|---|
| `object` | Root of every reference type; embeds `mutable std::atomic<uint32_t> ref_count_{1}`; `retain()` (relaxed) / `release()` (acq_rel; at 0, `__natpy_ti__(NATPY_TI_OP_DESTROY)` deletes the most-derived class -- `object`'s destructor is not virtual). |
| `Ref<T>` | Non-nullable handle; copy bumps refcount, move steals; `delete`d default/nullptr ctors. |
| `NullableRef<T>` | Nullable handle; `is_none()`, `unwrap()` → `Ref<T>` (throws NPE if None). |
| `natpy_make_ref<T>(args...)` | Factory: `Ref<T>(new T(args...))`. |
| `Nullable<T>` | Storage of a `T \| None` slot in a generic body: `NullableRef<U>` for a `Ref<U>` substitution, `std::optional<U>` for a value one, idempotent so nullability collapses instead of nesting (generics.md §7). |
| `natpy_none` | The `None` literal bound to a `T`/`T \| None` slot; converts to whichever nullable storage `T` resolves to. |
| `natpy_self_ref(this)` | A bare `self` stored as a value (a display element, a tuple slot, an assignment, a ternary arm, ...) adopted into a real `Ref<T>`; a `@value_type` self is `(*this)` instead ([collections.md §10](../02-runtime-library/collections.md#10-container-displays-element-evaluation-and-pep-448-unpacking)). |
| `natpy_display_elem<T>(v)` | One element of a PEP 448 unpacking display (`[a, *xs]`, built up in an IIFE), direct-list-initialized into the element type so narrowing stays a compile error ([collections.md §10](../02-runtime-library/collections.md#10-container-displays-element-evaluation-and-pep-448-unpacking)). |
| `natpy_is_none(x)` / `natpy_unwrap(x)` | Storage-agnostic `x is None` test and narrowing unwrap for a type-parameter-typed value; both have a non-nullable overload, so a body compiles for every substitution. |
| `Ref<T>::operator=(Ref&&)` | Move-assignment (`--no-gc`): release old, steal, null the source — zero traffic. `NullableRef<T>` and the GC backend already had it. |
| `natpy_borrow_to_owned<T>(T*)` / `natpy_borrow_to_nullable<T>(T*)` | Reconstruct an owning `Ref<T>` / `NullableRef<T>` from a borrowed raw pointer at a `T*` → owning-slot boundary (S5.5, [refcount-elision.md](../04-compiler-internals/refcount-elision.md)). |
| `std::move(handle)` at a true last use | The S5.5 pass steals instead of retaining where a value's live range ends into an ownership sink, whatever its destructor does ([memory-model.md §4](../01-type-system/memory-model.md)). |
| `T* c = p.get();` | A cursor: a local that only borrows a parameter through `->` — no handle, no retain, no release (S5.5 Phase 3). `T* c = this->f.get();` borrows what a field holds while nothing may store it (Phase 3i). |
| `x.natpy_deref()->m()` | A frame-bound `NullableRef<T>` local (deferred loop target, narrowed `T \| None` local/parameter) read only through `->` or as a borrowed `T*` argument: a null check and a raw pointer — no `unwrap()` retain/release pair (S5.5 Phase 5, [refcount-elision.md](../04-compiler-internals/refcount-elision.md)). So is a narrowed field nothing can store meanwhile; module variables keep `x.unwrap()->m()`. |
| `virtual public object` | On interfaces, so multi-interface classes keep one shared counter. |
| `Boxed<T>`, `natpy_box(const T&)`, `natpy_unbox<T>(const Ref<object>&)` | Wrap a value type into a reference-counted `object`; `box` is implicit when the destination is `object`; a box's NTI id is `T`'s, and `unbox` is an exact NTI test that raises `ValueError` when the object is not a `Boxed<T>` (see value-vs-reference.md §6, memory-model.md §5). |
| `natpy_try_cast<T>(p)` / `natpy_isa<T>(p)` | NTI: the `T` subobject of `p`'s object, or null / whether there is one; O(1) against compile-time ids, null-safe, looks through variance views ([runtime-type-info.md §5](../01-type-system/runtime-type-info.md)). |
| `natpy_downcast_ref<D>(ref)` / `natpy_downcast_nullable_ref<D>(ref)` | Checked narrowing of a handle on `natpy_try_cast`; `ValueError("Invalid cast from <class> to <target>")` on a mismatch (memory-model.md §2). |
| `natpy_cast_object<T>(o)` | `cast(T, o)` from `object`: `natpy_downcast_ref` for a reference `T`, `natpy_unbox` for a value, item by item for a tuple (memory-model.md §5); a nullable `T` keeps `None`. A wrong cast raises `ValueError`. |
| `NullableRef<T> == Ref<T>` / `Ref<T> == NullableRef<T>` (+ `!=`) | Mixed nullable/non-nullable comparison (e.g. a `str \| None`-returning call compared against a literal): `false` if the nullable side is None, else delegates to `Ref<T> == Ref<T>` (content equality for `str`, identity otherwise). Generic template, `object.h` (strings.md §3). |

See: [memory-model.md](../01-type-system/memory-model.md),
[classes-inheritance.md](../01-type-system/classes-inheritance.md),
[nullability.md](../01-type-system/nullability.md).

## 9. Function calls reference

| Python source | Transpiled C++ | Where |
|---|---|---|
| `def fn(a, b=20, z: MC \| None = None) -> R` | `R fn(int64_t a, int64_t b = 20, NullableRef<MC> z = nullptr)` | functions-and-calls.md §1–§2 |
| `fn(1)` | `fn(1)` (b, z omitted → C++ native defaults) | functions-and-calls.md §3 |
| `fn(1, 2, None)` | `fn(1, 2, nullptr)` | functions-and-calls.md §3 |
| `fn(b=10, a=2)` | `fn(2, 10)` (kwargs reordered to positional) | functions-and-calls.md §3 |
| `fn(b=10, a=3, z=MC())` | `fn(3, 10, natpy_make_ref<MC>())` | functions-and-calls.md §3 |
| `obj.fn(...)` (instance method) | `obj->fn(...)` (`self` → implicit `this`) | functions-and-calls.md §1 |
| `@staticmethod def m(...)` call `C.m(...)` | `C::m(...)` | modules.md §4 |
| `@classmethod def m(cls, ...)` call `C.m(...)` | `C::m(...)` (`cls` stripped) | modules.md §4 |
| `self`/`cls` used as a *value* (`return self`, passed to a `Ref<T>`-typed parameter, assigned to a `Ref<T>`-typed variable, appended to a `list[T]`, ...) | `natpy_self_ref(this)` | memory-model.md §2, control-flow.md's `Iterator[T]` note |
| `self.field` / `self.method(...)` (receiver, not a value use) | `this->field` / `this->method(...)` (unchanged, still a bare `this`) | functions-and-calls.md §1 |
| `@overload def f(x: int) -> int` / `@overload def f(x: str) -> str` + one implementation | `int64_t f(int64_t x)` and `Ref<str> f(Ref<str> x)`, each compiled from the implementation's body | functions-and-calls.md §11 |
| `f(b)` with `b: bool`, first accepting overload `f(x: int)` | `f(static_cast<int64_t>(b))` (exact match for the selected C++ overload) | functions-and-calls.md §11 |
| `@overload def f(x: cython.double) -> cython.double:` with a body of its own, next to `@overload def f(x: float) -> float: ...` | `double f__natpy_overload_0(double x)` compiled from the stub's own body, `double f(double x)` from the implementation's; `f(d)` with `d: cython.double` calls `f__natpy_overload_0(d)` | functions-and-calls.md §11a |

Default spelling (see [functions-and-calls.md §2](../03-semantics/functions-and-calls.md)):

| Default shape | Emitted C++ |
|---|---|
| `b: int = 20` | `int64_t b = 20` |
| `z: MC \| None = None` | `NullableRef<MC> z = nullptr` |
| `x: int \| None = None` | `std::optional<int64_t> x = std::nullopt` |
| `z: MC = MC()` | `Ref<MC> z = natpy_make_ref<MC>()` |
| `p: Point = Point(1, 2)` (`@value_type`) | `const Point& p = Point(1, 2)` |

Compile-time call-site errors (NatPy equivalents of `TypeError` at call time):
unknown keyword argument, duplicate argument, too many positional arguments,
missing required argument, `Ref<T>` defaulted to `None` (signature error). See
[functions-and-calls.md §5](../03-semantics/functions-and-calls.md).

See: [functions-and-calls.md](../03-semantics/functions-and-calls.md),
[modules.md §4](../03-semantics/modules.md),
[nullability.md](../01-type-system/nullability.md).

## 10. Properties reference

Python's `@property` decorator family and the `type(x)` introspection lower
onto renamed C++ members plus synthesized descriptor/class-descriptor
classes. Full detail: [classes-inheritance.md §7](../01-type-system/classes-inheritance.md).

| Python source | Transpiled C++ | Kind |
|---|---|---|
| `@property def age(self) -> V: ...` | `V __natpy_get_age();` (renamed member) | member |
| `@age.setter def age(self, value: S) -> None: ...` | `void __natpy_set_age(S value);` (`S` may differ from `V`: an asymmetric property) | member |
| `@age.deleter def age(self) -> None: ...` | `void __natpy_del_age();` | member |
| property descriptor singleton | `_Property<Ref<MyClass>, V, S>` instance (no per-property class), built on first use by `MyClass::type_npy7`'s inline accessor template `__prop_age<>()` | member |
| per-class type descriptor | nested `class MyClass::type_npy7` (virtually inherits its compiled bases' `type_npy7`, else `NatPy::rt::type` directly); a generic class or interface without properties: `using type_npy7 = NatPy::rt::generic_type;` (classes-inheritance.md §7) | member |
| `obj.age` (read) | `obj->__natpy_get_age()` | instance access |
| `obj.age = v` (write) | `obj->__natpy_set_age(v)` (`v` checked against `S`) | instance access |
| `obj.age += v` (augmented) | `obj->__natpy_set_age(obj->__natpy_get_age() + v)` (a non-trivial `obj` evaluated once) | instance access |
| `del obj.age` (delete) | `obj->__natpy_del_age()` | instance access |
| `MyClass.age` (class-level) | `NatPy::<module>::MyClass::s__class__()->template __prop_age<>()` | member |
| `type(x)` / `x.__class__` (reference class) | `NatPy::rt::natpy_cast_object<Ref<C::type_npy7>>(NatPy::rt::natpy_dynamic_class(x))` (C = `x`'s static type; `natpy_dynamic_class(x)` is `x->__class__()`, dispatched through the object's class's `NatpyDynOps`, then a sound downcast); an interface- or `object`-typed `x` keeps the flat `natpy_dynamic_class(x)` | member |
| `type(x).age` / `x.__class__.age` | same expression as above, then `->template __prop_age<>()` | member |
| `type(v)` / `v.__class__` (value type) | `NatPy::<module>::MyValue::s__class__()` (already concrete) | member |
| bare class name as value (`MyClass`, `MyClass == MyClass`) | `NatPy::<module>::MyClass::s__class__()` | member |
| `int` / `float` / `bool` / `object` / a runtime exception as value | `NatPy::rt::natpy_int_class()` / `natpy_float_class()` / `natpy_bool_class()` / `NatPy::rt::object::s__class__()` / `NatPy::rt::ValueError::s__class__()` | singleton |
| `type(None)` | `NatPy::rt::natpy_none_class()` | singleton |
| `type(f)` / `f.__class__` (a function, a closure, a `Callable`) | `NatPy::rt::natpy_callable_class(f)`: `function`, or `method` for a bound one | singleton |
| `MyClass::s__class__()` | `static Ref<MyClass::type_npy7>` lazily initialized via `natpy_make_ref<MyClass::type_npy7>()`; an erased class's is `natpy_generic_class_of(natpy_type_info<Box<T>>(), "Box", "<module>")` | member |
| `object::__class__()` | non-virtual `Ref<NatPy::rt::type> __class__()`, the `cls` entry of the most-derived class's `NatpyDynOps` (runtime-type-info.md §3a; no class overrides it) -- stays flat/erased; the *caller* downcasts (see `type(x)` row) | member |
| `type` builtin; `type`-typed value's `__class__` | `NatPy::rt::__type()` (builtin `Ref<type>` singleton, object.h) | singleton |
| `type(g)` (a generator) | `_Generator<T>::s__class__()` | member |
| `type(x)` (a native `cython.*` value) | the class of the Python number it is; `NatPy::rt::__type()` (builtin `Ref<type>` singleton, object.h) for a container | singleton |
| `property(...)` / `Property(...)` / 3-arg `type(...)` | compile error: `property(...) constructor syntax is not supported; use the @property decorator` | rejection |

Notes:

- There is no free accessor function for a property's `_Property<I, V, S>`
  singleton — the nested `type_npy7` class's `__prop_<name>()` accessor builds it on
  first use (only translation units that read it instantiate it), reachable directly (cross-module too, wherever `MyClass`'s header is
  included). `__prop_<name>`, not bare `<name>`, avoids colliding with
  `NatPy::rt::type`'s own inherited `__name__`/`__module__` identity fields.
- The per-class **type** descriptor is not a module-scope class/accessor.
  Every NatPy-compiled class (reference and value types alike, stdlib
  builtins included) carries a nested `MyClass::type_npy7` (for a generic
  class or interface without properties, an alias of the runtime's `generic_type`) plus
  `static Ref<MyClass::type_npy7> s__class__()`, defined inline so generic
  class templates get them too; a reference class's instances reach it from
  `object::__class__()`, whose `NatpyDynOps` entry calls the most-derived
  class's `s__class__()` (runtime-type-info.md §3a). `type(x)` / `x.__class__`
  lower to an `x->__class__()` call followed by a `natpy_cast_object` downcast to the
  concrete `Ref<C::type_npy7>` (C = `x`'s static type) -- sound because `x`'s
  runtime object is guaranteed to be `C`-or-a-subclass. A bare class name as
  a value lowers to `MyClass::s__class__()` directly (already concrete, no
  downcast). Value types (standard-layout structs, no virtuals) have no
  `__class__()`; their type goes through `s__class__()` only.
- `type` is a runtime-library class (`NatPy::rt::type`, object.h), not a
  `natpy_stdlib/builtins.py` one -- `object.__class__` needs a `type` value
  reachable without depending on the stdlib layer at all. Its `__name__`/
  `__module__` fields are `std::string_view` (always compile-time
  constants), not `str`; a Python-facing `__name__`/`__module__` attribute
  read wraps the field in a fresh `Ref<str>` since checker.cpp still types
  those reads as ordinary `str` (builtins.md §3b).

See: [classes-inheritance.md §7](../01-type-system/classes-inheritance.md),
[builtins.md §3b](../05-stdlib/builtins.md).

## 10a. Pattern matching reference

[pattern-matching.md](../03-semantics/pattern-matching.md). `s` is the subject, `p` a pointer the pattern keeps.

| Pattern | C++ condition |
|---|---|
| `case 1`, `case "a"`, `case Color.RED` | `s == 1`, `s == <literal>`, `s == Color::RED` |
| `case None` | `s.is_none()`, `!s.has_value()` |
| `case x`, `case _` | none: `else` |
| `case p1 \| p2` | `c1 \|\| c2`; plain classes, one class-tuple test |
| `case C()` | `natpy_isa<C>(s.get())` |
| `case C(x=1)` | `(p = natpy_try_cast<C>(s.get())) != nullptr && p->x == 1` |
| `case (a, 1)` on `tuple[int, int]` | `std::get<1>(s) == 1` |
| `case [a, 1]` on a `list` | `s->len() == 2 && s->natpy_item_at(1) == 1` |
| `case [a, *rest]` | `s->len() >= 1`; `rest` is `list(s[1:])` |
| `case {"k": 1}` on a `dict` | `(p = s->natpy_find(k)) != nullptr && *p == 1` |
| `case P if g` | the condition of `P`, its captures bound, then `&& g` |
| the case that takes every value left | none: `else` |

## 11. Runtime type tests (NTI)

Every runtime type test is an NTI lookup; no emitted code uses `dynamic_cast`
or `typeid`, and it compiles with `-fno-rtti` / `/GR-`.

| Python | C++ |
|---|---|
| `isinstance(x, C)`, `isinstance(x, Iterable[int])` | `NatPy::rt::natpy_isa<C>(x.get())` (`this` for `self`, `&(e)` for a caught `e`) |
| `isinstance(o, int)` / `float` / `bool` / a `@value_type` `V` | `natpy_is_int(...)` (a `bool` too) / `Boxed<double>` / `Boxed<bool>` / `Boxed<V>` |
| `isinstance(o, (A, B))` | `(natpy_isa<A>(p) \|\| natpy_isa<B>(p))` |
| `isinstance(x, t)`, `t: type` / `type[T]` | `NatPy::rt::natpy_isinstance_type(t.get(), p)`; a value operand `natpy_isinstance_type_value<V>(t.get())` |
| `issubclass(A, B)`, both bare class names | `true` / `false`, folded (`class_derives_from`) |
| `issubclass(a, b)`, `a`/`b` `type` values (a class name included) | `NatPy::rt::natpy_issubclass(a.get(), b.get())`: an id-only test on the two descriptors' `natpy_described` |
| a narrowed read of a handle | `natpy_downcast_ref<D>(x)` / `natpy_downcast_nullable_ref<D>(x)` |
| a narrowed `self` / caught `e` | `natpy_unchecked_cast<D>(this)` / `(*natpy_unchecked_cast<D>(&(e)))` |
| `cast(T, o)` from `object` | `natpy_cast_object<T>(o)`; an unbox is `natpy_unbox<T>(o)` |
| `type(x)` / `x.__class__` (reference `C`) | `natpy_cast_object<Ref<C::type_npy7>>(natpy_dynamic_class(x))`, an NTI lookup on the descriptor |
| dataclass `other.__class__ is self.__class__` | `natpy_dataclass_peer`: `other->__natpy_ti__()->id == self->__natpy_ti__()->id` |
| every class body | `NATPY_RT_TYPE_INFO(C)` (a non-generic class with a module `.cpp`: `NATPY_RT_TYPE_INFO_OWNED(C)` + the `__natpy_ti__` declaration, defined in the `.cpp` by `NATPY_RT_TYPE_INFO_DEFINE(C)`), `natpy_type_id`, `natpy_primary`, `natpy_bases`, `natpy_qualname` |
| `Callable[[A], R]` | `NatPy::rt::Function<R(A)>`: a `std::function` plus its identity (plain function / bound method / none), which `==` and `hash` use |
| `lambda: self.x` / a nested `def` reading `self` | `[=, __natpy_self = natpy_self_ref(this)]`, or `[=]` over the frame's `this` when proven not to outlive the call; `[=, *this]` in a `@value_type` (control-flow.md §2) |
| `obj.m` / `self.m` as a value | `natpy_make_bound_method<natpy_type_hash("m"), &C::m, Ref<C>, R, A...>(obj)`: owns the receiver; its identity is the (object, method) pair (operators-dunders.md §9) |

See: [runtime-type-info.md §5a, §6, §8](../01-type-system/runtime-type-info.md), [operators-dunders.md §9](../03-semantics/operators-dunders.md).
