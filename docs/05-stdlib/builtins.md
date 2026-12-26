# `builtins` module (stdlib layer)

> The stdlib-layer surface of `builtins`: the implicit-import mechanism that
> puts every one of its names in scope by default, the self-hosted exception
> subclass hierarchy declared in `natpy_stdlib/builtins.py`, the twelve
> generic sequence-consuming functions (`sorted`/`enumerate`/`zip`/`map`/
> `filter`/`sum`/`min`/`max`/`any`/`all`/`iter`/`reversed`), and the `property`/
> `_Property[I, V, S]`/`type` descriptor classes (§3b). Mirrors
> [tuple.md](tuple.md)'s split: this document covers only what actually lives
> in `natpy_stdlib/builtins.py` — the parts of CPython's `builtins` module
> that are compiler intrinsics or hand-written runtime-library primitives
> instead are cross-linked, not re-specified, in §4 below.

Source: `runtime/python/natpy_stdlib/builtins.py`.

## 1. The implicit-import mechanism

Every NatPy module gets an implicit `from builtins import <name>` synthesized
for each of `builtins`' own top-level classes/functions/variables, so
`builtins` symbols are in scope everywhere without an explicit import — the
same "always available" property CPython gives its own `builtins` module.

This is a driver-level mechanism, not a `builtins.py`-level one: it runs as
step **S2.5** of the compiler pipeline, in `src/driver/driver.cpp`, after
outlining (S2) and before import-graph construction (S3). Concretely, for
every discovered module other than `builtins` itself, the driver:

- collects `builtins`' own top-level class/function/variable names from its
  `ModuleOutline`;
- skips any name the importing module already binds itself (its own
  top-level `class`/`def`/assignment of that name, or an explicit
  `from X import <name>` it already wrote) — ordinary shadowing wins, no
  special rule needed;
- appends a synthesized `from builtins import <remaining names>` edge to that
  module's own import list, *after* its own declared imports (so an explicit
  `from builtins import X` a user already wrote is never duplicated) and
  *before* S3 (so the implicit dependency becomes a real import-graph edge,
  guaranteeing `builtins` resolves in an earlier wave than anything that uses
  it).

A reader of this doc needs only that contract, not the C++ itself: any name
declared at `builtins.py`'s top level is automatically visible, unqualified,
in every other module, unless that module shadows it.

The builtins the compiler lowers by name — `len(x)`, `range(n)`, `list(x)`, `abs`, `print`, `isinstance`, `min`,
... (checker.cpp's `type_of_call`, emit_source.cpp's `emit_call`) — follow the same binding: they apply only while
the name still denotes the builtin. A local, a parameter (`len: Callable[[list[int]], int]`), a nested `def`, a
module-level `def`, variable or class, or an import (`from helpers import grow as len`, `import m as len`) of that
name is what CPython calls, so the call is an ordinary call of it. The checker records the decision on the call
(`TypedAnnotations::callee_name_rebound`); codegen and the S5.x analyses read it instead of re-deciding by
spelling, so no pass takes the module's own `len(L)` for the length of `L`. **Gap note:** as of
this writing, [module-resolution.md](module-resolution.md) documents the
stdlib-as-library-bundle mechanism, but not this implicit-import
step — S2.5 is driver-level import-graph synthesis, a distinct mechanism
from it. This doc is the mechanism's canonical reference until/unless
module-resolution.md is extended to cover it.

## 2. The exception hierarchy

`builtins.py` declares ten exception subclasses, all ordinary NatPy
reference-type classes (no special-cased codegen — see
[../02-runtime-library/exceptions.md §5](../02-runtime-library/exceptions.md)):

| Class | Inherits |
|---|---|
| `ArithmeticError` | `Exception` |
| `ZeroDivisionError` | `ArithmeticError` |
| `OverflowError` | `ArithmeticError` |
| `AttributeError` | `Exception` |
| `NameError` | `Exception` |
| `RuntimeError` | `Exception` |
| `NotImplementedError` | `RuntimeError` |
| `RecursionError` | `RuntimeError` |
| `StopIteration` | `Exception` |
| `MemoryError` | `Exception` |

Each takes a single `msg: str` constructor argument and forwards it to
`super().__init__(msg)`, exactly the shape
[../02-runtime-library/exceptions.md §5](../02-runtime-library/exceptions.md)
specifies for any user-defined `Exception` subclass.

### Boundary with the runtime-library primitives

`Exception`, `LookupError`, `KeyError`, `TypeError`, `IndexError`, `ValueError`,
`AssertionError`, and `NullPointerException` are **not** declared in
`builtins.py` — they are the eight hand-written runtime-library primitives
specified in
[../02-runtime-library/exceptions.md §1](../02-runtime-library/exceptions.md),
real C++ classes in `runtime/include/natpy_rt/exceptions.h`, already
implicitly available without any import (recognized by name in
`sema/types.cpp`'s `resolve_name`, exactly like `int`/`str`). They live in
the runtime library rather than here because the runtime library itself
raises them — `natpy_normalize_and_check_index`, `natpy_normalize_slice`,
`Ref<T>::unwrap`, compiler-emitted `assert` lowering — from C++ code that
cannot depend on compiled `natpy_stdlib` output. Every ten classes in the
table above build on top of those eight (all but `StopIteration` inherit
`Exception` directly or transitively; `StopIteration` inherits `Exception`
directly).

`ValueError` is a special case worth calling out: NatPy source may `raise
ValueError(...)` directly (not just subclass it) even though it's a runtime
primitive, not a `builtins.py` class — this has its own codegen path
(checker.cpp/emit_source.cpp); see
[scope-triage.md](scope-triage.md)'s sequence-consuming-builtins row for the
implementation note. The same path works for any of the eight, checked
*after* a module's own same-named class/import so a user's own `class
ValueError:` is never confused with the runtime builtin — the "identity, not
spelling" rule also used for `Iterable`/`Sequence`/`Mapping`/`Iterator` (see
AGENTS.md).

## 3. The sequence-consuming functions

Twelve functions, each written once, generically, over
`typing.Iterable[T]` (the minimal marker interface, `builtins.py`'s `_Iterable[T]`) rather than
`Sequence[T]`:

```python
def sorted[T, U = int](items: Iterable[T], key: Callable[[T], U] | None = None, reverse: bool = False) -> list[T]: ...
def enumerate[T](items: Iterable[T], start: int = 0) -> Iterable[tuple[int, T]]: ...
def zip[T, U](a: Iterable[T], b: Iterable[U], strict: bool = False) -> Iterable[tuple[T, U]]: ...
def map[T, U](fn: Callable[[T], U], items: Iterable[T]) -> Iterable[U]: ...
def filter[T](fn: Callable[[T], bool], items: Iterable[T]) -> Iterable[T]: ...
def sum[T: (int, float)](items: Iterable[T]) -> T: ...
def min[T, U = int](items: Iterable[T], key: Callable[[T], U] | None = None, default: T | None = None) -> T: ...
def max[T, U = int](items: Iterable[T], key: Callable[[T], U] | None = None, default: T | None = None) -> T: ...
def any[T](items: Iterable[T]) -> bool: ...
def all[T](items: Iterable[T]) -> bool: ...
def iter[T](items: Iterable[T]) -> Iterator[T]: ...
def reversed[T](items: Iterable[T]) -> Iterator[T]: ...
```

Behavioral notes:

- **Lazy, not eager, except `sorted`.** `enumerate`/`zip`/`map`/`filter` are
  real `yield`-based generators; `iter`/`reversed` return a real
  `Iterator[T]` (`iter` is a one-line `return items.__iter__()` forward;
  `reversed` prefers a declared `__reversed__` when the argument is
  `Reversible[T]` — real `isinstance(items, Reversible[T])`-narrowed
  dispatch, dunder-methods.md §8 — and otherwise falls back to eagerly
  materializing a reversed `list[T]` and returning its iterator). Only
  `sorted` is genuinely eager, matching CPython's own `sorted()`, which
  really does return a materialized `list`. This mirrors
  `dict.keys()`/`.values()`/`.items()` ([scope-triage.md](scope-triage.md)),
  themselves real `yield`-based generators (lazy, zero-copy).
- **`sorted` takes `key=`/`reverse=`**, matching CPython's
  `sorted(iterable, key=None, reverse=False)` semantics (CPython itself makes
  both keyword-only — `sorted(iterable, /, *, key=None, reverse=False)` — so
  every call site must use keyword syntax for them to stay
  differential-testable against real CPython execution). The signature is
  doubly-generic, `[T, U = int]`: `U` is the type `key(x)` maps each element
  to (e.g. `sorted(words, key=len)` sorts `list[str]` by `int` length), with
  the same bare `<` ordering requirement `T` already has in the keyless path
  (operators-dunders.md's `__lt__` row) — no separate bound is declared,
  since `U`'s `<` is a C++ template requirement only actually enforced at
  the instantiation a `key=` call site triggers. `U = int`, not `U = T`: a
  `key=`-omitting call (`sorted(seq)`) leaves the `key` argument's slot
  entirely absent from the emitted C++ call (functions-and-calls.md §3's
  "omit trailing defaulted params"), so `U` needs some concrete default for
  that instantiation to compile at all — `U = T` does not work in this
  compiler (type-parameter default resolution does not have sibling type
  parameters in scope when resolving another parameter's default), so
  `U = int` is used instead (an
  arbitrary placeholder that trivially satisfies `<`; the `key=None` branch
  never actually touches a `U` value at that instantiation, but the
  branch's `U`-typed code still has to compile). Internally, `sorted`
  computes each element's key once up front into a parallel `list[U]`
  (CPython's own one-`key()`-call-per-element approach, not one per
  comparison) and runs the same stable insertion sort over both lists in
  lockstep; `reverse=True` flips the shift condition's operand order rather
  than reversing the finished ascending list, preserving CPython's
  stability guarantee (equal-key elements keep their original relative
  order) in both directions. See `builtins.py`'s own `sorted` body comment
  for the full trace, including why the guard-clause `if key is None: ...
  return` shape (rather than `if key is not None: ... else: ...`) is
  required — this compiler's `if`/`else` narrowing only narrows a no-`else`
  body that always exits, not an `else` branch (nullability.md §4).
- **What `sorted`/`list.sort` compare must have a `<`.** With no key (or
  `key=None`) they compare the elements; with one, the key's results only, so
  a `@value_type` record with no ordering sorts fine by a field
  (`key=lambda e: e.y`). A `@value_type` with no `__lt__` (its own or
  `@dataclass(order=True)`'s) in the compared position — directly, or inside a
  tuple or `T | None` — is CPython's `TypeError` at the first comparison and a
  compile-time error here
  (reference classes keep the address-ordering fallback, operators-dunders.md
  §8). A key that is `None` only at run time cannot be seen statically: the
  sort then raises CPython's `TypeError` itself, and only once it holds two
  elements to compare (`NatpyPythonOrderable`, collections.h).
- **`sum` is `Sequence[int] -> int` only**, not generic over `T`: there is no
  generic "T's zero" mechanism in this compiler for CPython's `sum([]) == 0`
  (no numeric type-parameter bound, no `T()` default-construction
  convention); there is no way to synthesize one for a value-typed `T` via
  this module's own `cast`/`natpy_unbox<T>` special form (`natpy_unbox<T>` takes a
  `Ref<object>`, not a raw numeric literal) — see `builtins.py`'s own header
  comment for the full trace.
- **`any`/`all` take any iterable** and test each element's Python
  truthiness (`natpy_truthy`, which a type-parameter operand of `if`/`not`
  always routes through): `all(["a", ""])` is `False`.
- **`zip` takes one to five iterables**, stopping at the shortest
  unless `strict=True`, which raises CPython's `ValueError` on a length
  mismatch. Its result is a fixed tuple with one slot per iterable, so there
  is one function per arity: `zip` itself for two, and `_zip1`, `_zip3`,
  `_zip4`, `_zip5`, which the checker names by the number of arguments
  (`TypedAnnotations::builtin_variant`). `zip(*rows)`, whose arity only exists
  at run time, is a compile error. An iterator is asked, and gives its item,
  before the following one is asked, so `zip(it, it)` pairs the items of one
  iterator.
- **`max(a, *xs)` and `max(a, b, key=f)`** (and `min`) are the one-iterable
  form over the display `[a, *xs]`; two or more plain arguments are a chain of
  comparisons that builds no list.
- **`iter(x)`** is a one-line `return x.__iter__()` forward — the single-
  argument form only; CPython's two-argument `iter(callable, sentinel)`
  form is unimplemented.
- **`min`/`max` need a `<` from what they compare** — the elements, or with a
  key only the key's results, so `min(objs, key=...)` takes elements with no
  ordering of their own. The checker judges it at the call
  (`check_sort_orderable_at_call`), stricter than for a sort: a reference class
  with no `__lt__` is rejected instead of ordered by address. Tuples and lists
  order by their elements, an `IntEnum`/`StrEnum` member as its `int`/`str`.
  `default=None` is a compile-time error: the result type is the element's.
- **An empty `[]` among the operands** is built as the others are: `max([], [1])` compares two `list[int]`.
- **None has no order.** `sorted`, `min`, `max` and a tuple or list `<` that
  reach a None raise CPython's `TypeError`.
- **`min`/`max` over a mix of `int` and `float` return a `float` -- a design decision.** With two or more
  arguments the operands are widened as `+` would widen them (an `int` next to a `float` becomes a `float`) and
  compared in that type, so `max(1, 0.5)` is `1.0`, where CPython returns the `int` `1` itself (and
  `max(2, 2.0)` is `2.0` where CPython keeps whichever came first). The static type of the result is one
  machine number, so arithmetic on it stays native. CPython's answer would need `int | float`, a boxed `object`
  that every later operation unboxes and dispatches on. When fidelity and speed conflict like this, NatPy picks
  speed and documents it here. The values compare equal either way; only the type (and so `repr`, `str`,
  `isinstance`) can differ. Code that needs the original object compares explicitly:
  `a if a >= b else b`.
- **`min`/`max`'s single-iterable form takes `key=`/`default=`**, matching
  CPython's `min(iterable, *, key=None, default=None)` semantics (both
  keyword-only in real CPython, so every call site should use keyword syntax
  for them to stay differential-testable). Doubly-generic `[T, U = int]`,
  the exact same shape and for the exact same reason as `sorted`'s own
  `[T, U = int]` above (`U = T` does not work here either — this
  compiler's type-parameter default resolution has no sibling type
  parameters, including `T`, in scope while resolving `U`'s own default,
  the same restriction `sorted`'s own comment already documents). `default=`
  returns its value instead of raising
  `ValueError` on an empty iterable, via the same guard-clause-exit
  `is None` narrowing `functools.reduce`'s `initial=` argument uses
  (`functools.py`); as with `reduce`, `default=None` is indistinguishable
  from "no default given" (an accepted narrowing vs. real CPython, which
  can legitimately return `None` when `default=None` is passed explicitly).
  The keyless path is a distinct loop body from the `key=` path (not one
  loop branching on `key is None` per iteration) so the common case doesn't
  pay a per-element `key()` call/extra comparison it doesn't need. An int
  literal `default=` against a `float` iterable (`max((x for x in floats),
  default=0)`) widens to `T` like any literal argument and compiles. On an
  empty iterable it returns `0.0` where CPython returns the `int` `0`: the
  same `int`/`float` design decision as the multi-argument form above.
- **`key=`/`default=` need a `key`/`default`-typed local, not a call-site
  literal Callable directly bound to a non-Optional `Callable[...]`.** A
  `key=` argument's declared parameter type is `Callable[[T], U] | None`
  (`std::optional<NatPy::rt::Function<U(T)>>`), a non-deduced context two levels
  deep — passing a local declared as the bare `Callable[[T], U]` (not
  `| None`) fails to deduce `U` against it ("could not match 'std::optional'
  against 'Function'"), confirmed against a real build. Declare the
  local `Callable[[T], U] | None` before passing it as `key=`, exactly as
  `sorted`'s own existing call sites already do
  (`tests/cases/builtins_sequence.py`) — not new to this change, but worth
  repeating here since it is the first thing a `key=` call site on `min`/
  `max` is likely to hit.
- **`min`/`max` also accept 2+ separate positional arguments**
  (`max(a, b)`, `min(a, b, c, ...)`), not just the single-iterable form
  above — CPython's own `min`/`max` are really two argument-count-dispatched
  overloads (`min(iterable, *, key=None, default=None)` vs
  `min(arg1, arg2, *args, key=None)`), and `@overload` signatures must
  share their implementation's parameter list and cannot be generic
  ([functions-and-calls.md §11](../03-semantics/functions-and-calls.md)), so
  the 2+-argument shape cannot be a second `min`/`max` signature here. It's instead handled as its own CPython-argc-dispatch call shape in
  checker.cpp's `type_of_call`/emit_source.cpp's `emit_call`, mirroring
  `range(...)`'s own precedent (§ above) — every argument must share one
  comparable type (numeric primitives may mix, promoting to `float` exactly
  like `pow()`/`divmod()`), lowered to a plain `<`-chasing comparison chain
  with no intermediate collection built. This argc-dispatched form has no
  callable slot to route a `key=` through and `default=` isn't part of
  CPython's own signature for it either, so both stay unsupported here — a
  `kw_args`-non-empty check in checker.cpp rejects `max(a, b, key=...)` as a
  compile error rather than silently ignoring the keyword.

### Why `Iterable[T]`, and why not every container

This section states the scope limitation callers need to know. There is no
dedicated `abc.h` C++ header and no `begin()`/`end()` range-for mechanism
backing these functions' iteration: `Iterable[T]`/
`Iterator[T]`/`Sequence[T]`/`Reversible[T]`/`Collection[T]`/`Container[T]`/
`Sized`/`Mapping[K, V]` are themselves ordinary compiled classes declared in
`natpy_stdlib/builtins.py` (§abc hierarchy near the top of that file), and
every function in §3 above just writes a plain `for x in items:` (or, for
`min`/`max`/`iter`/`reversed`, calls `items.__iter__()` directly) — dispatched
through the general `Iterable[T]`/`Iterator[T]` protocol (control-flow.md §1),
the same mechanism any user-defined `Iterable[T]` implementer gets, not a
container-specific fast path.

Because `Iterable[T]` is the weakest bound in that hierarchy, every builtin
container that formally inherits it passes these functions directly, with no
manual `list(...)` build-up — only a container declared with *no* ABC
inheritance at all needs one:

| Container                              | Status | Why                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
|-----------------------------------------|---|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `list[T]`, `str`                        | Passes directly | `Sequence[T]` (`Reversible[T]`, `Collection[T]` → `Iterable[T]`) via real C++ inheritance.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `set[T]`, `frozenset[T]`                | Passes directly | `Collection[T]` → `Iterable[T]` via real C++ inheritance (unordered, so only `Iterable[T]`-shaped functions accept it — no `Sequence[T]`-only function exists in §3 to exclude it from anyway).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `dict[K, V]`, `OrderedDict[K, V]`       | Passes directly (iterates keys, matching CPython); `.keys()`/`.values()`/`.items()` are separately `Iterator[...]`-typed and also pass directly | `Mapping[K, V]` → `Collection[K]` → `Iterable[K]` via real C++ inheritance. `dict[K, V]` declares ordinary `yield`-based generator `keys()`/`values()`/`items()` methods matching `Mapping[K, V]`'s own `-> Iterator[K]`/`Iterator[V]`/`Iterator[tuple[K, V]]` signatures — lazy, zero-copy. A generator method overriding a method that is none gets a compiler-synthesized override (`generator_adapts_to_interface`/`generator_hides_base_method`, checker.cpp/emit_header.cpp) that returns what it declares, a real `Ref<Iterator[T]>` (`natpy_stdlib/builtins.py`'s `Generator[T]` wrapping the coroutine) under the method's own name.                                                                                                                                                                                                                                              |
| `tuple[T0, ...]`                        | Needs a manual `list(...)` build-up first | No interface at all — and a heterogeneous tuple has no single element type to name as `T` anyway.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `bytearray`, `bytes`                    | Passes directly | `_ByteSeq(Sequence[int])` (natpy_stdlib/builtins.py) -- both byte types are `Sequence[int]` via real C++ inheritance, iterate through `__iter__`, and yield real `int` elements; `bytearray` is also a `MutableSequence[int]`. |
| `range`                                 | Needs `list(some_range)` first — real Python's own idiom, not a NatPy-only method | `range` is a flat `@value_type` struct with no vtable slot ([§3a](#3a-range)), so it structurally cannot implement any virtual-dispatch interface no matter what methods it grows. `emit_call`'s `list(...)` codegen special-cases a `range`-typed single argument into an O(1)-per-element counting loop over `range`'s own `len()`/`__getitem__` (`src/codegen/emit_source.cpp`), rather than the annotation-driven empty-construction path `list(...)` otherwise takes. A NatPy-only-named method (e.g. `range.to_list()`) is rejected: it would have no CPython counterpart, and the fixture battery differential-tests every `kind=case expect=run` fixture against genuine CPython execution with no implicit stdlib injection on the CPython side (`tests/harness/run_tests.py`'s `oracle_run`), so such a method could never appear in a differential-tested fixture. |

One more caller-visible consequence, since these are C++ function templates
(PEP-695 `[T]`): `T` must be deducible from the argument's *exact static
type*, and template argument deduction does not look through
derived-to-`Iterable<T>` base-class conversions. A `list[int]` cannot be
passed straight into `sorted(...)`; the caller must first bind it to an
explicitly `Iterable[T]`-annotated local (the upcast happens at that
assignment), then pass the local:

```python
nums: list[int] = [3, 1, 2]
seq: Iterable[int] = nums
ordered: list[int] = sorted(seq)
```

The same restriction applies one level further for *chained* generic-function
calls: a call like `iter(iter(x))`, where the inner call's own result feeds
directly into the outer call as an argument, does not compile today — the
checker never substitutes a free generic function's own type parameters
against a given call's argument types (generics.md's "real C++ templates"
design leaves that to the C++ compiler's template argument deduction), so
the inner call's statically-known return type can still literally spell the
callee's own unsubstituted `T`, which has no meaning at the outer call site.
Bind the inner call's result to a locally-annotated variable first (same
shape as the `list[int]` example above) and pass that instead.

See `tests/cases/builtins_sequence.py` for the full set of
call-site shapes this implies, across list/str/dict/set/tuple/range,
including `sorted`'s own `key=`/`reverse=` call-site shapes specifically
(`reverse=` alone, `key=` alone over both `int` and `str` elements, both
together, and a stability check).

## 3a. `range`

`range` is a real, flat `@value_type` dataclass in `builtins.py` — three
`int` fields (`start`, `stop`, `step`), no list/dict backing at all
(scope-triage.md's `range` row). It has three ordinary NatPy-stdlib Python
methods:

```python
@dataclass(frozen=True)
@value_type
class range:
    start: int
    stop: int
    step: int

    def __getitem__(self, index: int) -> int: ...  # O(1), negative-index aware
    def len(self) -> int: ...                        # O(1), CPython's own formula
    def contains(self, value: int) -> bool: ...       # O(1), not a scan
```

A `range` with step 0 is an **empty range**, not an error (CPython raises `ValueError` at
construction; NatPy deliberately does not, [control-flow.md §3](../03-semantics/control-flow.md)):
`len` is 0, `contains` is `False`, `r[i]` raises `IndexError("range object index out of range")`, and
a `for`/comprehension over it runs zero iterations. No `range` method divides by `step` for step 0.

**`range` where an `Iterable[int]`/`Sequence[int]` is expected.** `range` is
a flat value struct, so it cannot sit in a reference-typed `Iterable[int]` slot
itself. Like a fixed tuple converting to `tuple[int, ...]` (tuple.md §6), a
`range` flowing into such a slot -- or into `Iterable[T]`/`Sequence[T]` of a
generic callee, binding `T = int` -- is wrapped in `_RangeSequence`, a
stdlib `Sequence[int]` view over the range (O(1) `len`/indexing/`in`, lazy
iteration, never a materialized list): `sum(range(n))`, `sorted(range(n))`,
`enumerate(range(3), 5)`. `for i in r:` over a stored `range` takes the same
view (only a direct `for i in range(...):` gets the native counting loop).

`x in some_range` lowers through `natpy_int_container_contains` (collections.h), so a
non-integral operand is never narrowed into `contains`: `1.5 in range(3)` is `False` and
`1.0 in range(3)` is `True`, as in CPython (collections.md §6a).

`len`/`contains` are plain method names, not `__len__`/`__contains__` —
NatPy's `len()` builtin and `in`/`not in` operator are both compiler
intrinsics (checker.cpp/emit_source.cpp) with no generic per-user-class
dunder dispatch mechanism for either one yet (unlike `__getitem__`, which
already has one via the subscript-to-`operator[]` path every value type
gets). Each of those two compiler intrinsics gained its own small,
by-name `range` branch instead — the same by-hand special-casing
`len`/`in` already do for `list`/`dict`/`set`/`str`.

**What's compiler-native, not stdlib Python, and why.** Two things about
`range` could not be expressed as ordinary methods on the class above, so
they live in the compiler instead:

1. **The constructor's CPython-shaped 1/2/3-arg overload set**
   (`range(stop)` / `range(start, stop)` / `range(start, stop, step)`).
   NatPy's dataclass-derived constructors always require exactly as many
   arguments as fields, and a `@value_type` dataclass's synthesized
   constructor is not an overloadable `__init__`
   ([functions-and-calls.md §11](../03-semantics/functions-and-calls.md)), so
   nothing lets a 1- or 2-arg call bind against `range`'s 3-field
   constructor. `sema/checker.cpp`'s
   `type_of_call` recognizes a bare, unshadowed `range(...)` call as its
   own shape (mirroring how `round`/`pow` already dispatch on argument
   count) and `codegen/emit_source.cpp`'s `emit_call` fills in CPython's
   own defaults (`start=0`, `step=1`) textually at the call site.
2. **`for i in range(...):`** is lowered directly to a native C++
   counting loop — no `range` value is even constructed, and no
   `Generator<T>`/coroutine is involved. See
   [../03-semantics/control-flow.md §3](../03-semantics/control-flow.md)
   for the full "why not route through `__iter__`" reasoning; in short, `range(n)` is
   almost certainly the single most common loop shape in real Python
   code, and paying a coroutine-frame allocation plus a suspend/resume
   pair per iteration for it would be a real, avoidable regression, not a
   neutral generalization — this compiler already prefers a direct,
   non-virtual fast path over generic dispatch for the hot common case
   wherever one is available (`List<T>`'s own `begin()`/`end()` over
   `Sequence<T>`'s virtual dispatch is the existing precedent). This
   lowering is recognized purely by the *iterable expression's own AST
   shape* — a direct, unshadowed `range(...)` call as the `for`
   statement's `iter` — not by static type, so it is deliberately narrow:
   a `range` value constructed earlier and stored in a variable can still
   be indexed, measured, and tested with `in`, but writing
   `for i in some_stored_range:` is **not** supported (falls through to
   the generic iteration path, which has no `begin()`/`end()` for a bare
   value-type struct and fails to compile). This mirrors, and does not
   extend, `abc.h`'s own explicitly-deferred scope boundary around
   implicit `__iter__` dispatch through a stored instance.

See `tests/cases/subscripting_ranges.py` (the for-loop lowering, including
empty and negative-step ranges, and loop-variable-reassignment safety) and
`tests/cases/subscripting_ranges.py` (indexing, `len()`, `in`/`not in`, and
storing/passing a `range` value) for the fixtures.

## 3b. `property`, `_Property[I, V, S]`, and `type`

The `@property` descriptor family is declared in `builtins.py` as real,
self-hosted reference classes — the *decorators* and the descriptor/class-
descriptor *synthesis* are compiler-native S2/S4/S5/S6 machinery, but the
classes the synthesized descriptors inherit from are ordinary stdlib Python
here. `type` itself is **not** one of them: it is a runtime-library class
(`NatPy::rt::type`, `runtime/include/natpy_rt/object.h`), because
`NatPy::rt::object` (every reference type's implicit base) needs a `type`
value reachable from its own `__class__()` without depending on the stdlib
layer at all — `natpy_stdlib/builtins.py` itself compiles *against* the
runtime library, so the dependency can't run the other way. Because `type`
can't reference the stdlib-compiled `str`, its `__name__`/`__module__` fields
are `std::string_view` instead — sound only because every value passed to
them is a compile-time string constant (a class's own name/module, `builtins`
itself for the `object`/`type` singletons).

```python
class property:
    @abstractmethod
    def __get__(self, instance: object) -> object | None: ...
    @abstractmethod
    def __set__(self, instance: object, value: object) -> None: ...
    @abstractmethod
    def __delete__(self, instance: object) -> None: ...

class _Property[I, V, S](property):
    fget: Callable[[I], V]
    fset: Callable[[I, S], None]
    fdel: Callable[[I], None]

    def __init__(self, fget: Callable[[I], V], fset: Callable[[I, S], None],
                 fdel: Callable[[I], None]) -> None:
        self.fget = fget
        self.fset = fset
        self.fdel = fdel
    def __get__(self, instance: object) -> object | None:
        return self.fget(cast(I, instance))
    def __set__(self, instance: object, value: object) -> None:
        self.fset(cast(I, instance), cast(S, value))
    def __delete__(self, instance: object) -> None:
        self.fdel(cast(I, instance))
```

```cpp
// runtime/include/natpy_rt/object.h -- NOT natpy_stdlib/builtins.py
class type : virtual public NatPy::rt::object {
public:
    std::string_view __name__;
    std::string_view __module__;
    type(std::string_view name, std::string_view module) : __name__(name), __module__(module) {}
    static NatPy::rt::Ref<NatPy::rt::type> s__class__() { return NatPy::rt::__type(); }
    // `x.__class__` of a class object is `type`: every class object (`C::type_npy7`)
    // shares `type`'s NatpyDynOps, whose `cls` entry is `s__class__()`
    // (runtime-type-info.md §3a).
};
```

The compile-time and runtime shape of all three is specified in
[classes-inheritance.md §7](../01-type-system/classes-inheritance.md) — that is
the normative doc for the lowering (`@property` → `__natpy_get_*`, descriptor
class synthesis, `MyClass.age`, `type(x)`, `del`). This section records the
stdlib surface and the **deliberate divergences from CPython**:

- **`type(x)` returns a class type value, not a dynamic type object.** For
  any class it returns that class's per-class type value — a reference
  instance's `x->__class__()` (dispatched through the object's class's
  `NatpyDynOps`, [runtime-type-info.md §3a](../01-type-system/runtime-type-info.md)), or a value type's
  `MyValue::s__class__()` — as a `Ref<NatPy::rt::type>`; for unknown/abstract
  receivers it returns the builtin `type` singleton behind `NatPy::rt::__type()`.
  The type value is also reachable as `instance.__class__` and as a bare class
  name used in an expression position (`x = MyClass`, `MyClass == MyClass`)
  — all three resolve to the same per-class singleton
  (`classes-inheritance.md §7`).
- **`property` is abstract, `_Property[I, V, S]` is concrete.** `property` is
  abstract (pure virtual `__get__`/`__set__`/`__delete__`); `_Property[I, V, S]`
  — a generic (`PEP 695 [I, V, S]`) subclass, `V` the getter's value type and
  `S` the setter's (they differ for an asymmetric property, e.g. a `T | None`
  getter over a `T` setter) — provides the typed, concrete
  `__get__`/`__set__`/`__delete__` wrappers *and* stores `fget`/`fset`/`fdel`
  as plain `Callable`-typed fields set in `__init__`, so it is directly
  instantiable: each property is a single `_Property<Ref<MyClass>, V, S>` object,
  constructed once by its accessor function with three lambdas forwarding to
  `__natpy_get_<name>`/`__natpy_set_<name>`/`__natpy_del_<name>` — there is no
  per-property descriptor *class* any more. Because `Property` is generic it
  compiles as a **C++ template**, so its wrapper bodies are header-only.
  Calling a `Callable`-typed field like `fget` (as opposed to a method) is a
  general checker capability (`sema/checker.cpp`'s
  `type_of_callable_field_call`), not special-cased to `Property`.
- **Real `typing.cast(type, value)`, type-first.** The `_Property[I, V, S]`
  wrapper bodies bridge from the object-typed descriptor protocol into the
  typed `fget`/`fset`/`fdel` via `cast(I, instance)` / `cast(S, value)` —
  real `typing.cast`'s argument order, matching CPython's own. `typing.cast`
  is recognized as a bare-name intrinsic in checker.cpp's `type_of_call`,
  independent of import provenance.
- **`type` is a runtime-library reference class with `__name__`/`__module__`
  fields** (`std::string_view`, not `str`, per this section's own opening
  note) and a module-level `NatPy::rt::__type()` singleton
  (`runtime/include/natpy_rt/object.h`, not `builtins.py`). It virtually
  inherits `NatPy::rt::object`, so `object.__class__()`'s own default
  implementation can return it directly. It compares by reference identity
  like any reference class, so two distinct classes never compare equal
  merely by sharing a `__name__`/`__module__`. `__name__`/`__module__` are
  spelled with their real CPython dunder names directly (no name-mangling
  concern the way a Python class body field would have, since this is C++,
  not compiled Python) — reading them off a `type` value (or off an instance
  via its class) is checked as ordinary `str` all the same (CPython's own
  `type.__name__`), so codegen wraps the raw `std::string_view` field in a
  fresh `Ref<str>` at every read (`emit_source.cpp`'s `emit_attribute`).
  `__class__` on an instance returns the class type value. `NatPy::rt::__type()`
  is native-only — there is no real-Python equivalent object, so it is never
  exercised by a differential fixture — and is the `__class__` of `type`
  itself (`type.__class__ is type`, the one self-referential case that breaks
  the recurrency).

The `type` builtin is *implicit in scope* like every other `builtins`
top-level name (§1) even though it isn't declared in `builtins.py` itself —
the compiler treats it as always-visible the same way it does `object` (both
resolve through `sema/types.cpp`'s `TypeResolver::resolve_name`, not through
any module's symbol table) — so `type(x)` works unqualified everywhere. The
introspective single-arg `type(x)` is distinct from the *constructive* 3-arg
`type(name, bases, dict)` form, which is rejected at type-check (see above).

### 3c. Codecs and `int` methods

`builtins.py` also hosts the one text codec (`_Codecs`: utf-8/ascii/latin-1, the
`strict`/`replace`/`ignore`/`backslashreplace` handlers) behind `str.encode`,
`bytes.decode` and `bytes(text, encoding)` (strings.md §8), and `_int_ops`, the
static methods the checker maps `n.to_bytes(...)`, `int.from_bytes(...)`,
`n.bit_length()` and `n.bit_count()` onto (`int` is a bare scalar with no class of
its own; scope-triage.md, numeric types).

## 4. What's NOT in `builtins.py`

Two categories of CPython `builtins` names are deliberately absent from
`natpy_stdlib/builtins.py`'s source — not missing, just implemented
elsewhere, per the rubric in
[overview.md §2](overview.md):

- **The eight runtime-library exception primitives** — see §2's boundary
  discussion above.
- **Compiler intrinsics and hand-written runtime-library types**: `print`,
  `str`, `repr`, `hash`, `id`, `abs`, `round`, `pow`, `divmod`, `ord`, `chr`,
  `issubclass`, `callable` (leaf compiler-recognized calls, in the same
  spirit as `len`/`cast`), and the builtin type constructors themselves —
  `int`, `float`, `bool`, `str`, `list`, `dict`, `set`, `frozenset`, `tuple`,
  `bytes`, `bytearray`, `object`. These clear
  [overview.md §2](overview.md)'s justification bar for a C++ primitive (core
  container/value surface, or a numeric/bit-level operation with no
  reasonable Python-level implementation) and are specified in
  `02-runtime-library/` and `99-codegen-reference/mapping-tables.md`, not
  here. A reader looking for `print`'s or `str`'s behavior should go to
  those documents, not this one — `builtins.py`'s source file itself has no
  declaration for any of these names to find.
  - Having no declaration means having no C++ symbol to take a reference to,
    so passing one of these names as a *value* (`sorted(words, key=len)`,
    `map(int, xs)`) is lowered to an inline adapter lambda over the target
    `Callable[[P], R]` slot's argument type — and that slot is also what
    keeps `int`/`float`/`bool`/`str`/`type` readable as type names
    everywhere else. See
    [functions-and-calls.md §10](../03-semantics/functions-and-calls.md) for
    the rule and its limits.
  - `ord`/`chr` bridge into a new UTF-8 codepoint decode/encode pair in
    `runtime/include/natpy_rt/string.h` (`utf8_decode_codepoint`/
    `utf8_encode_codepoint`) via `natpy_ord`/`natpy_chr` (`repr.h`).
  - `id(x)` lowers to `natpy_id` (`numeric.h`): the address of the object `x`
    refers to, so it is the same int for every alias, base-class handle and
    `object` handle of one live object, and different for two live objects
    (`dict[int, ...]` keyed by `id(obj)` works). The address is unique only
    while the object is alive -- a freed or collected object's address can be
    reused. `x` must be a reference type (a class instance, a container,
    `str`/`bytes`, `object`, any of them `| None`); a value (`int`, `float`,
    `bool`, a tuple, a `@value_type`, an enum member, a `Callable`) is copied,
    not shared, so `id()` of one is a compile error. `id(None)` is one fixed
    non-zero value. A function, a class or a lambda is not an object with identity
    either, and `key=id` / `map(id, xs)` over a value type is the same compile
    error as `id(1.5)`. A module that defines its own `id` (a `def`, a class, a
    parameter, a local) or imports one (`from lib import id`) uses that one, as
    for any other name; the builtin is only what an unbound `id` means.
  - `issubclass(A, B)` on two bare class names is decided at compile time by
    walking the class hierarchy (`class_derives_from`, checker.cpp) and lowers
    to a literal `true`/`false`. Otherwise each argument must be a `type` /
    `type[C]` value (a class name, `type(x)`, `x.__class__`, a `type`-typed
    variable; not `type | None`), and the call is a run-time NTI test,
    `natpy_issubclass` ([runtime-type-info.md §5a](../01-type-system/runtime-type-info.md)).
    Anything else is a compile error. The tuple form `issubclass(a, (B, C))`
    is not supported.
  - `callable(x)` is decidable purely from `x`'s *static* type (a
    `Callable[...]`-typed value, or a class declaring `__call__`, is `true`;
    any other concrete class is `false`) and also folds to a literal
    `true`/`false` — a statically `object`-typed argument is a compile
    error (no generic runtime "has `__call__`" probe exists). A bare
    top-level function name used as a value only synthesizes a `Callable`
    type when bound against a declared `Callable[...]`-typed parameter
    (e.g. `map(fn, ...)`'s first argument) — used directly as a
    freestanding expression like `callable(some_function)`, it has no
    resolved type yet and hits the same "not decidable" diagnostic; a
    known, narrow gap, not a design decision.
- **`hex`/`oct`/`bin`/`ascii`** are ordinary NatPy-stdlib Python
  (`builtins.py`), not intrinsics — `hex`/`oct`/`bin` are digit-table-lookup
  loops over `int` (the same shape as `bytearray.hex()`); `ascii(x)` calls
  the `repr()` intrinsic (works over any type) and then escapes every
  non-ASCII codepoint using `ord()`/`chr()`.

## 5. What's still missing from CPython's `builtins`

Not re-litigated here — see [scope-triage.md](scope-triage.md) for the full
per-name reasoning where it already exists. Names from CPython's real
`builtins` module with no NatPy equivalent yet, as a pointer list:

- `getattr` / `setattr` / `hasattr` / `vars` / `dir` — dynamic
  attribute/introspection access, in tension with the "no duck typing, no
  dynamic type synthesis" exclusions
  [scope-triage.md](scope-triage.md) already applies elsewhere (`enum`,
  `namedtuple`, `collections.abc`'s `ABCMeta`).
- `compile` / `eval` / `exec` — no VM, nothing to introspect against
  ([scope-triage.md](scope-triage.md)'s "Code Objects" exclusion).
- `open` / `input` — real OS/filesystem and stdin interaction; not yet
  triaged as its own scope-triage.md row (the closest existing entry is the
  `os` package's own deferred exclusion).
- `globals` / `locals` — dynamic runtime introspection, same category
  as `getattr`/`dir` above. (`type()`'s single-arg introspective form and `id()`
  are implemented — see [§3b](#3b-property-_propertyi-v-s-and-type) and §4 —
  but `globals`/`locals` remain excluded.)
- `complex` — excluded, no signal of need ([scope-triage.md](scope-triage.md)).
- `NotImplemented` / `Ellipsis` — excluded
  ([scope-triage.md](scope-triage.md); `NotImplemented`'s role is already
  replaced by NatPy's compile-time dunder-mismatch error).

## Open design questions

(none remaining in this document)

## See also

- [../02-runtime-library/exceptions.md](../02-runtime-library/exceptions.md) —
  the eight hand-written runtime-library exception primitives this module's
  hierarchy builds on.
- `runtime/include/natpy_rt/abc.h` — the `Sequence<T>` interface and its
  `begin()`/`end()` design note, the mechanism §3's functions depend on.
- [overview.md](overview.md) — the "NatPy-Python first, C++ primitive only
  when justified" rubric §4 applies to explain what's excluded from this
  file.
- [scope-triage.md](scope-triage.md) — the sequence-consuming-builtins row
  (implementation notes and incidental compiler fixes) and the per-name
  triage for names listed in §5 above.
- [module-resolution.md](module-resolution.md) — the stdlib-as-library-bundle
  mechanism; does not yet cover the §1 implicit-import mechanism
  (see the gap note there).
- [tuple.md](tuple.md) — the structural template this document follows.
