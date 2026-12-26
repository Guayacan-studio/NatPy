# `tuple` — core backing (a runtime-library primitive, not stdlib Python)

> `tuple` gets real, codegen-synthesized C++ backing instead of being built
> as NatPy-stdlib Python over `list`/`dict` — the same footing as `list`,
> `dict`, `int`, `float`, and `str`. This document specifies that core: the
> backend mapping, value-type treatment, and the sequence primitives
> (indexing/`__len__`/iteration). The handful of `tuple` *methods*
> (`count`, `index`) are stdlib-layer functions written against this core
> — see [../05-stdlib/tuple.md](../05-stdlib/tuple.md) — exactly
> the split already established for `str` (core in
 > [strings.md](strings.md) §1–§5, methods in
 > [../05-stdlib/scope-triage.md](../05-stdlib/scope-triage.md) via
 > [../04-compiler-internals/cpp-glue.md](../04-compiler-internals/cpp-glue.md)).

## 1. Why not stdlib Python

The default rule for new *stdlib* surface
([05-stdlib/overview.md §2](../05-stdlib/overview.md)) is: it is ordinary
NatPy-compilable Python over `list`/`dict`, unless a concrete justification
forces a compiler-native exception. `tuple`'s *core* fails that bar the same
way `list`/`dict`/`str`'s core does — it needs a dedicated C++ backing, so it
lives here in `02-runtime-library/`, not in `05-stdlib/`.

A Python `tuple[int, str, float]` is **heterogeneous per slot** — a
fundamentally different shape from `tuple[int, int, int]`. `list[T]`'s
`std::vector<T>` backing is homogeneous by construction and cannot express
this without one of two unacceptable compromises:

- **Box every element to `object`** (`list[object]`-style storage) — this
  erases static per-slot typing and forces `natpy_box()`/`natpy_unbox<T>()` on every
  access, defeating the value-type/no-boxing performance thesis that is
  NatPy's whole premise (see
  [../01-type-system/value-vs-reference.md](../01-type-system/value-vs-reference.md)).
- **Lose static typing at the tuple boundary** — accept `object` elements
  and give up compile-time slot-type checking entirely, which contradicts
  NatPy's strict-typing foundation (`AGENTS.md` §4).

Neither is acceptable, so `tuple` is treated the same way `@value_type`
dataclasses already are: a fixed-shape, statically-typed, flat aggregate,
synthesized by the compiler rather than hand-written once per shape by a
user or transcribed from CPython source. `tuple`'s core representation is as
fundamental to NatPy as `list`/`dict`/`int`/`float`/`str`'s — all of which
have their core representation and primitive operations specified in this
`02-runtime-library/` section — so it belongs here, not filed as a stdlib
exception.

## 2. Backend mapping

| NatPy type | C++ backend | Notes |
|---|---|---|
| `tuple[T0, T1, ..., Tn]` | `std::tuple<T0, T1, ..., Tn>` | One `std::tuple` instantiation per distinct shape encountered in a module — not a bespoke generated struct. Using the standard-library `std::tuple` directly (rather than a hand-rolled struct) gets `std::get<I>`, structured bindings, and existing `std::hash` composition support for near-free, and is standard C++17. |

```python
# Python (NatPy source)
point: tuple[int, int] = (3, 4)
record: tuple[int, str, float] = (1, "alice", 9.5)
```

```cpp
// C++ (emitted) — a distinct std::tuple instantiation per shape.
std::tuple<int64_t, int64_t> point = std::tuple{3, 4};
std::tuple<int64_t, Ref<builtins::str>, double> record =
    std::tuple{int64_t{1}, natpy_make_ref<builtins::str>("alice"), 9.5};
```

A display of two or more elements is built braced (`std::tuple{...}`, class
template argument deduction), never as `std::make_tuple(...)`: a braced
list's elements are evaluated left to right on every C++ compiler, as
CPython evaluates a display, while a function call's arguments are evaluated
in an unspecified order (right to left on MSVC). A one-element display keeps
`std::make_tuple(x)` — a braced `std::tuple{t}` over a tuple `t` would copy
`t` rather than wrap it. A bare `self` element is adopted into a `Ref<T>`
(or dereferenced, on a `@value_type`), like every stored value. A display
with a PEP 448 `*src` entry (`(a, *t)`) is covered in
[collections.md §10](collections.md#10-container-displays-element-evaluation-and-pep-448-unpacking):
it stays fixed-shape when every unpacked source is itself a fixed-shape tuple,
and is a `tuple[T, ...]` (§6) otherwise.

## 3. Value-type treatment: immutability, layout, equality, hashing

`tuple` follows the same value-type conventions as `@value_type` dataclasses
(flat, stack-allocatable, no refcounting of the tuple itself — though
reference-typed elements like `str` still carry their own `Ref<T>` handle
inside the flat layout, exactly as in
[strings.md §2](strings.md)'s mixed-dataclass example):

- **Immutable**: mirrors `str`'s approach — no `setitem`, no mutating
  methods. Once constructed, a tuple's slots never change, matching
  Python's own immutability guarantee for `tuple`.
- **Passed as `const std::tuple<...>&`**, whatever its size, like a
  `@value_type` ([value-vs-reference.md §4a](../01-type-system/value-vs-reference.md)):
  a body that rebinds the parameter rebinds its own copy, and an argument the
  call could change (a module variable, a field, a list element) is passed as
  a copy, so neither side can tell it was a reference.
- **Structural equality**: two tuples are equal iff every slot compares
  equal, reusing the same "value types compare by content" rule already
  documented for `@value_type` structs
  ([collections.md §6](collections.md)). `std::tuple`'s built-in
  `operator==` already does this lexicographically, matching Python's
  tuple equality semantics directly.
- **Hashable iff every element is hashable**: `PythonHasher`'s tuple
  overload ([collections.md §6](collections.md)) combines each slot's hash
  with CPython's own xxHash-style tuple algorithm — the same code
  `tuple[T, ...]` uses (§6), so equal fixed and variable-length tuples hash
  equal. A tuple
  containing an unhashable element (e.g. a mutable `list`) is a
  compile-time type error in NatPy rather than CPython's runtime
  `TypeError` on `hash()` — consistent with NatPy's general preference for
  pushing dynamic-runtime errors to compile time wherever static typing
  makes that possible.

## 4. Sequence surface: element type, iteration, indexing, `in`, `len`, truthiness

A literal-integer index (`record[0]`, and a negative one counting from the
end, `record[-1]`) lowers directly to `std::get<N>(record)` and types as that
slot's own type. A literal index past either end is a compile-time error
(`tuple index out of range`, mypy's own rejection of the same shape) rather
than CPython's runtime `IndexError`.

Every other sequence operation needs **one element type** for the whole
tuple: the **join** of its slot types (checker.cpp's `join_types`) — the
slots' own type when they all agree (`tuple[int, int, int]` → `int`), their
nearest common class when they are all classes (`tuple[Square, Rect]` →
`Shape`, the first class both derive from, type arguments included), and
a number both hold when a slot is a `cython.*` native scalar ([primitives.md
§2.1a](../01-type-system/primitives.md): `tuple[int32_t, int]` → `int`), and
`object` otherwise (`tuple[int, str]`). The same join types a ternary and an
`and`/`or` chain ([operators-dunders.md §10](../03-semantics/operators-dunders.md)).
The join never *converts* a value:
an `int` next to a `float` joins to `object`, not `float`, so a `1` read back
out of `(1, 2.0)` still prints `1`. A `None` slot makes the join nullable;
an empty or unknown shape joins to `object`. Each slot reaches the element
type through `natpy_convert_elem` (`object.h`): boxed into `object`, upcast
to a base class, never numerically converted. A `(...)` display with a `None`
element (`for x in (1, None):`) joins its elements the same way, `int | None`
there. Two tuples of one length join slot by slot ([collections.md §10](collections.md)):
`("a", None) if c else ("b", 1)` is a `tuple[str, int | None]`.

| Operation | Lowering (`natpy_rt/tuple.h`) | Type |
|---|---|---|
| `for x in t:` / `[... for x in t]` | `for (T x : natpy_tuple_items<T>(t))` — the converted slots as a `std::array` | join `T` |
| `t[i]`, `i` known only at runtime | `natpy_tuple_getitem<T>(t, i)` (CPython's normalization, `IndexError: tuple index out of range`); a tuple of up to 8 slots selects the one slot by a compare chain the optimizer inlines (no indirect call), a larger one by a per-slot table of converting accessors — either way no copy of the whole tuple and no reference-count traffic on the slots not read. A homogeneous constexpr `Final` tuple is read through its array companion instead (below) | join `T` |
| `t[a:b:c]`, literal bounds | the fixed tuple of the slots taken, `std::make_tuple(std::get<I>(t)...)` | `tuple[...]` |
| `t[a:b]`, a runtime bound | `tuple[T, ...]` (§6) conversion, then its own slicing | `tuple[T, ...]` |
| `x in t` / `x not in t` | `natpy_tuple_contains(t, x)` — `==` against every slot; a slot with no direct comparison to `x`, or a nullable one, compares through `object`, where differently-typed values are simply unequal (`2 in (1, "a")`) and `None` equals only `None` | `bool` |
| `len(t)` | `natpy_tuple_len(t)` — the arity, `t` still evaluated | `int` |
| `if t:` / `not t` / `bool(t)` | `natpy_truthy(t)` — truthy iff it has slots; a nullable tuple is also falsy when `None` | `bool` |

A module-level `Final` tuple of literals (nested too) is an `inline constexpr`
(modules.md §6.4a), and `len(T)` of a `Final` tuple folds to its arity wherever
`len` is the builtin; a literal display whose elements are bare names, literals,
a sign on a numeric literal or nested displays of those is emitted braced
(`std::tuple{...}`), the others through a sequenced temporary per element (MSVC
evaluates a constructor's arguments right to left).

A module-level constexpr `Final` tuple whose slots all spell **one** C++ type (`tuple[float, float]` x N, nested
tuples of one shape included) is emitted with a companion `inline constexpr std::array<E, N> <name>__natpy_arr`
(built from the tuple by `natpy_tuple_as_array`; never odr-used, so free where nobody indexes), and a runtime
`T[i]` of it (the name itself, `from m import T` or `m.T`, not shadowed by a local) lowers to
`T__natpy_arr[natpy_normalize_and_check_index(i, N, "tuple index out of range")]` — one indexed load the optimizer
can fold, vectorize or unroll, with CPython's negative-index normalization and `IndexError`. The check is dropped
(`T__natpy_arr[static_cast<size_t>(i)]`) only when `i` is the target of a `for i in range(...)` loop whose range
is provably `[0, B)` with `B <=` the arity — `range(B)`, or a literal non-negative start and a positive literal
step, `B` an int literal or `len(X)` of a fixed tuple — and neither the loop body nor its `else` can rebind `i`
(any assignment, augmented assignment, walrus, `del`, `for`/`with`/`except`/pattern/import binding, nested def or
class of that name, a parameter of that name, `global`/`nonlocal`); a `while` index, a comprehension's index and
every other expression keep the check. A heterogeneous tuple has no companion and keeps `natpy_tuple_getitem`.

Iterating through the materialized `std::array` keeps the loop an ordinary
range-based `for`, so `break`/`continue`/`return` in the body behave exactly
as in any other loop. A `for` over a tuple into a **pre-declared** name
(`x: Shape` declared earlier in the function) iterates at that name's own
declared type instead of the join — Python's `for` rebinds the function's own
variable — and every slot must be assignable to it (an `object` target takes
any slot, a class target a slot of that class or a subclass); an incompatible
slot is a compile-time error.

`+` and `*` follow the arity, which is part of the type: `(1, "a") + (2.5,)` is a `tuple[int, str, float]`
(`std::tuple_cat`) and `(0,) * 3`, with a literal count of at most 32 slots in all, a `tuple[int, int, int]`. Next to a
`tuple[T, ...]`, or times any other count, a fixed tuple is converted to a `tuple[T, ...]` first (§6), and so is the
result.

### 4a. Unpacking targets (`a, b = c, d`, `(a, b), *rest = ...`)

An unpacking target — of an assignment, a `for` statement or a comprehension
(control-flow.md §1b) — is a `Tuple`/`List` of targets nested to any depth,
with at most one starred element per level; each element may be a `Name`,
`Attribute` or `Subscript` (the swap idiom `a[i], a[j] = a[j], a[i]`), except
in a comprehension, which binds names only. checker.cpp's `bind_target`/
`plan_unpack` decide, level by level, how the value is read:

- A fixed `tuple[T0, ..., Tn]` value — including a literal `(...)` display,
  whose elements type the slots even when the literal as a whole has no
  complete tuple type (`a, b = 1, None`) — gives each target its own slot's
  type, read through `std::get<I>`; the arity is checked at compile time. A
  tuple display with a `*src` entry has no per-element slots to read either:
  it unpacks by its own resolved type — a fixed shape by `std::get<I>`, a
  `tuple[T, ...]` (§6) with the runtime length check.
- A runtime-sized value — `tuple[T, ...]`, `list[T]` or
  any other `Sequence[T]` — gives every target `T`; its length is checked when
  the program runs (`natpy_check_unpack_count`/`natpy_check_unpack_min_count`,
  CPython's exact `ValueError` messages) and slots are read through
  `getitem`/`__getitem__`, counting from the end after a star.
- A starred target binds a fresh `list[...]` of whatever the other targets
  leave (`natpy_tuple_slice_list`/`natpy_sequence_slice_list`): the join of
  those slots for a fixed tuple, `T` for a sequence.
- Anything else (a `set`, a generator) is a compile-time error: there is no
  index to read its slots back through. So is a value that may be `None`,
  unless it is narrowed non-null first (`if quad is not None: top, bottom =
  quad`) — every tuple operation accepts a narrowed name or attribute chain,
  reading it through the same non-null shadow codegen already emits.

Lowering (`emit_source.cpp`'s `emit_unpack`): the whole value is evaluated
exactly once into a stack temporary, ahead of every target write — required
for correct swap semantics under aliasing, mirroring Python's own "evaluate
the right-hand side fully, then assign left-to-right" rule — then each
element target reads its own slot and binds it through the same per-kind
emission an ordinary `Name`/`Attribute`/`Subscript` assignment uses,
recursing into a nested `Tuple`/`List`:

```cpp
// C++ (emitted) — arr[i], (arr[j], n) = arr[j], (arr[i], 3)
auto __unpack0 = std::tuple{arr->getitem(j), std::tuple{arr->getitem(i), INT64_C(3)}};
arr->setitem(i, std::get<0>(__unpack0));
auto __unpack1 = std::get<1>(__unpack0);
arr->setitem(j, std::get<0>(__unpack1));
n = std::get<1>(__unpack1);
```

The temporary is a copy, not a reference: an element target may rebind the
very variable the value was read from (`xs, n = xs + [3], len(xs)`).

## 5. Methods live in the stdlib layer

`tuple.count(value)` and `tuple.index(value[, start[, stop]])` are **not**
part of this core document — once the sequence surface in §4 exists, they
are ordinary NatPy-stdlib Python functions written against it. This is the
same split `str` already has: core indexing/length/iteration here in
`02-runtime-library/`, methods in the stdlib layer. See
[../05-stdlib/tuple.md](../05-stdlib/tuple.md) for that methods-layer
content and [../05-stdlib/scope-triage.md](../05-stdlib/scope-triage.md)
for its (c)-classification.

## 6. Variable-length homogeneous tuples: `tuple[T, ...]`

`tuple[T, ...]` — any number of elements, all of type `T` — is a separate
representation from the fixed shapes above. §1's objection to `list[T]`-style
storage was losing *per-slot* typing; a homogeneous tuple has no per-slot
types to lose, so it is backed exactly like `list[T]`: the stdlib class
`builtins._VarTuple[T]` (`natpy_stdlib/builtins.py`, a `_Sequence[T]`), an
immutable `ListStorage<T>` behind a `Ref<_VarTuple<T>>`. Python-visible it
*is* `tuple`: `type(t).__name__ == "tuple"`, `isinstance(t, tuple)`, and its
`repr` is tuple-shaped (`()`, `('x',)`, `(1, 2)`). A fixed tuple held as `object` is boxed as this
class too, so it is an `Iterable[J]` at runtime (value-vs-reference.md §6).

| Operation | Lowering |
|---|---|
| `x: tuple[int, ...]` | `Ref<NatPy::builtins::_VarTuple<int64_t>>` (the resolver maps the `...` form; codegen's annotation renderer too) |
| `tuple()`, `tuple(iterable)` | `_VarTuple<T>` construction, `T` from the iterable |
| `tuple(xs)`, `xs: list[T]` | `_VarTuple<T>::natpy_from_list(xs)`: the list's storage, taken or copied whole (below) |
| `t[i]` / `t[a:b:c]` | `getitem(i)` (`IndexError: tuple index out of range`) / a new `_VarTuple` |
| `len`, `in`, iteration, `count`, `index`, `+`, `*`, `<`…`>=`, `hash` | ordinary dunders on the class |
| `t[i] = x` | compile-time error: `'tuple' object does not support item assignment` |
| `a, b = t` | runtime-length-checked unpack (`ValueError: not enough / too many values to unpack (expected N, got M)`) |

**`tuple(xs)` of a list takes the list's storage** when `xs` is the list's only handle: the two classes hold the same
`ListStorage<T>`, so `return tuple(result)` moves its three words instead of copying the items. `natpy_from_list` takes
the handle by value; a temporary, a comprehension's value and a local at its last use
([refcount-elision.md](../04-compiler-internals/refcount-elision.md), Phase 2) arrive as the only one, and the count
tells (`natpy_sole_handle`). Any other list -- an alias, a field, an iterator or a caller's frame still holds it -- is
copied in one allocation, and so is every list under SGCL, which cannot tell, and one that uses less than half of the
room it grew, so that the tuple does not keep the rest. An argument of another class or element type goes through `__init__`.

**A fixed tuple converts wherever a `tuple[T, ...]` — or any class a
`tuple[T, ...]` is, `Sequence[T]`/`Collection[T]`/`Iterable[T]`/
`Container[T]`/`Reversible[T]` — is expected**, since a fixed `std::tuple`
itself is none of them. The checker marks a fixed-shape value flowing into
such a slot — an assignment (`nodes: Collection[Node]; nodes = (a, b)`),
argument (`sum((1, 2))`, `xs.extend((3, 4))`), return, attribute or
container-literal element, dict key or value, or the other operand of a
dunder such as `t + (4,)` — and codegen wraps it in
`_VarTuple<T>::natpy_from_fixed(...)`, converting each element (boxing a
value into an `object` element type). `T` is the slot's own element type, or
the tuple's element join (§4) where the slot's is still a generic function's
type parameter; every slot must fit `T`, or it is a compile-time error. An
`int` or `bool` element converts to a `float` one, and a `tuple[int, int] | None`
converts to a `tuple[int, ...] | None`, keeping its `None`.
`==`/`!=`/`<`/`<=`/`>`/`>=` between the two forms compare elementwise without
converting the fixed side twice.

**The same rule applies inside a tuple.** A tuple display flowing into a
`tuple[A, B]` slot puts each element into its own slot as if it flowed there
alone, to any depth: `(1, (2, 3))` fills a `tuple[int, tuple[int, ...]]`,
`(Sub(), None)` a `tuple[Base | None, Base | None]`, `(1, [])` a
`tuple[object, list[int]]`. The display is built once, directly as
`std::tuple<slots...>{...}`, with the elements evaluated in order. A fixed
tuple that is not a display (a variable, a call) converts element by element
only where C++'s own `std::tuple` conversion does not reach: a boxed value, a
handle that is or becomes nullable, a view (`Iterable[Dog]` as an
`Iterable[Animal]`), a function of another signature, a nested tuple of another
kind. An item with no such conversion (`list[int]` for `list[str]`, an object with
`__call__` for a `Callable`) is a compile error. A
walrus into a typed local and each target of `a, b = value` (§4a) are slots
like any other.

A value-preserving `or`/`and`, or a ternary, whose operands are fixed tuples of
different shapes (`quad or ()`, `(1, 2) if c else ()`), or a fixed tuple next to a list (`pair or []`), has no
single fixed shape to type as: each fixed-tuple operand is viewed as the
`tuple[T, ...]` of every fixed-tuple operand's slots joined (an empty `()`
adds none), and the operands meet at their nearest common class —
`tuple[T, ...]` itself, or `Sequence[T]` next to a `list[T]` (the list stays a
real list, so `print(pair or [])` still prints `[]`). A fixed-tuple operand is
converted only once it is the one selected.

`BaseException.args` ([exceptions.md §5](exceptions.md)) and PEP 750
t-strings ([strings.md §9](strings.md)) are both typed with it.

## 7. Named tuples are not supported

`typing.NamedTuple` and `collections.namedtuple` are rejected (`cannot import name 'NamedTuple' from
'typing'`, `unresolved type name 'NamedTuple'`) with a diagnostic that names the replacement. A
named tuple is a tuple *and* a class at once -- indexable, unpackable, comparable with plain
tuples, hashable, with fields by name -- and a static type here is one or the other: a fixed
`tuple[T0, ..., Tn]` is a `std::tuple` with no field names, a class is a reference or value type
with no positional protocol. Write the one the code actually uses:

- fields read by name: a frozen `@dataclass` (add `@value_type` for a small immutable value
  type, [value-vs-reference.md §2](../01-type-system/value-vs-reference.md));
  `dataclasses.astuple(p)` still gives the tuple;
- only unpacked or indexed: a plain `tuple[int, int]`, with a type alias for the name
  (`type Point = tuple[int, int]`).

Code that does both reads the fields by attribute and unpacks through `astuple`.

## Open design questions

- **Tuple-shape explosion.** Not expected to matter at v1 scale (the same
  cost model as ordinary C++ template proliferation); revisit with a real
  fixture only if it becomes a measured compile-time or binary-size concern.

## See also

- [../05-stdlib/tuple.md](../05-stdlib/tuple.md) — the stdlib-layer
  `tuple` methods (`count`/`index`) built on this core.
- [../05-stdlib/overview.md](../05-stdlib/overview.md) — the rubric this
  document argues `tuple`'s core clears.
- [../05-stdlib/scope-triage.md](../05-stdlib/scope-triage.md) — where
  `tuple`'s methods and its `frozenset` dependent are
  classified.
- [../01-type-system/value-vs-reference.md](../01-type-system/value-vs-reference.md) —
  the `@value_type` conventions this design mirrors.
- [collections.md](collections.md) — the `PythonHasher`/`PythonEquator`
  composition this reuses, and `list`/`dict`'s parallel core-primitive
  treatment.
- [strings.md](strings.md) — the precedent for the core-vs-stdlib-methods
  split this document follows.
