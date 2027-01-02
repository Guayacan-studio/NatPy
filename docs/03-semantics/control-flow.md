# Control Flow — Loops, Lambdas, and Closures

> Mapping Python loop semantics and closures onto idiomatic C++: range-based
> `for` for iteration, by-value-only closure capture (a deliberate deviation
> from Python's shared-cell semantics — mutate-after-capture is a compile
> error, not silently miscompiled), comprehensions as plain loops
> that fill a collection ahead of the expression that uses it (§4), and function-scoped locals,
> the walrus and loop/`try` `else:` clauses across C++'s block scopes (§5).

## 1. Loops (`for x in <iterable>:`)

Python's `Iterable`/`Iterator` protocol does not structurally match C++'s
`begin()`/`end()`-sentinel-comparison concept (a `begin()`/`end()` pair
assumes a fixed, non-owning cursor type with `!=`/`++`/`*` — Python's
protocol is a single stateful object with `__next__`), so a single universal
C++20 range-based `for` / ADL `begin()`/`end()` pair is not the general
lowering. The real `typing.Iterable[T]`/`Iterator[T]` interfaces
(`01-type-system/generics.md`) need more than that pair can express.

The design is two-tiered:

- **Statically-known-concrete fast path** (`list[T]`, and `range`'s own
  dedicated native-counting-loop path, §3 below): the compiler lowers
  directly to a non-virtual C++ range-based `for` over that type's own
  *internal* `begin()`/`end()` members (not exposed as `list[T]`'s
  Python-visible iteration protocol) — this is what the worked example below
  shows, a deliberate, allowed optimization because it's observably identical
  to the general protocol.
- **General/abstract case** (anything typed `Iterable[T]`/`Sequence[T]`/
  `Mapping[K, V]`/`Iterator[T]`, or a user class implementing one of them —
  dynamic dispatch required): lowered to the explicit protocol-call form
  instead, per `typing.Iterable[T].__iter__`'s own docstring
  (`natpy_stdlib/builtins.py`):
  ```cpp
  {
      auto __iter_src = <iterable expr>;      // or `auto&&` for an unrebound local, below
      auto __it = __iter_src->__iter__();
      while (__it->__next__()) {
          <ElemType> x = __it->__value__();
          ... loop body ...
      }
  }
  ```
  **The loop owns what it iterates.** The iterated expression is bound by value (`auto`: the
  prvalue itself, or a copy of the `Ref` handle), not by `auto&&`, unless it is a bare local the
  loop body never rebinds. An `auto&&` bound to `std::get<0>(f())` (the lowering of `f()[0]`) or to
  a field of a temporary refers into an object that is destroyed, or released under `--no-gc`, at
  the end of the declaration, so `for x in f()[0]:`, `for x in make().items:` and the same
  iterables in a comprehension would read freed memory. The by-value handle also pins the
  iterated object against the body rebinding the name or field it came from, as CPython's
  iterator does. The same rule applies to the `str` and `list` fast paths and to comprehension
  `for` clauses.

  One exception to the `.__iter__()` call shown above: when `<iterable
  expr>`'s *static* type is already `Iterator[T]` itself (or a subtype —
  identity-checked, `type_mapping.cpp`'s `is_builtin_iterator_type`), the
  `.__iter__()` call is skipped and `__it` is bound directly to
  `__iter_src`. This matters for exactly one shape: a generator-shaped
  method's real, covariant override (see this doc's `GeneratorImpl<T>`
  paragraph below, and `01-type-system/generics.md`)
  already returns a real `Ref<Iterator[T]>`, so `for x in
  some_countdown.__iter__():` iterates that value directly.
  `Iterator[T]` DOES override `__iter__` to `return self` (the usual Python
  idiom, matching real CPython's `abc.Iterator` docs) — bare `self`/`cls`
  used as a first-class value (as opposed to the receiver of a method
  call/field access, which still compiles to a bare `this` pointer)
  compiles to `natpy_self_ref(this)` (`runtime/include/natpy_rt/object.h`,
  both the SGCL and `--no-gc` backends), which adopts the already-live,
  already-managed raw pointer into a proper new `Ref<T>` handle. Skipping
  the redundant `.__iter__()` call for an already-`Iterator[T]`-typed
  iterated expression (described above) is an independent performance
  optimization — see `natpy_stdlib/builtins.py`'s `Iterator[T]` class for
  the rationale.

  `Iterator[T].__next__(self) -> bool` (advances, returns whether a value is
  now available) + `Iterator[T].__value__(self) -> T` (reads the current
  value) is itself a deliberate deviation from CPython's exception-based
  `__next__()`/`StopIteration` — avoids exception-based end-of-iteration
  signaling for performance; see generics.md's own note on this. (The builtin `next(it)` with no default is the one
  place that still raises `StopIteration`, when asked for an element an exhausted iterator does not have: see
  dunder-methods.md §8.)
  `str`/`bytes`/`bytearray` (alongside `list[T]`'s own fast path above) are
  a third, direct fast-path case, with no `.__iter__()` call: each is a real
  stdlib class (module `builtins`) that codegen reads by itself. `str` has its
  own internal member `begin()`/`end()` pair, whose `CharIterator` yields
  `Ref<builtins::str>` per codepoint. A `bytes` never changes, so the loop
  range-fors over its `std::vector<uint8_t>` field (`natpy_storage()`); a
  `bytearray`, which the body may resize, is read by index, its length again
  before each byte, as a `list` is (`packed_loop`, in comprehensions too). `dict`/`set`/`frozenset` are not in
  this category: they are real stdlib classes with genuine `__iter__`
  methods and route through the general/abstract protocol case above.
  An *ordinary* generator call (§3's coroutine lowering) is a fourth,
  separate case: it types as the raw `GeneratorImpl<T>` coroutine handle
  (`generator.h`) with its own `begin()`/`end()`-shaped C++20-coroutine
  iterator adapter, never routed through the `Iterable[T]`/`Iterator[T]`
  protocol at all — *unless* the generator-shaped method is overriding an
  `Iterable[T]`/`Iterator[T]`-shaped base method, in which case codegen
  wraps it in `natpy_stdlib/builtins.py`'s `Generator[T]` class (a real,
  compiled `Iterator[T]`) instead, and *that* value goes through the
  general/abstract protocol case above like any other `Iterator[T]`. See
  this doc's `GeneratorImpl<T>` paragraph below and generics.md for the full
  split.

  A fixed-shape `tuple[T0, ..., Tn]` (a `std::tuple`, not a range) is a
  fifth case: its slots, each converted to the one element type the loop
  variable has (their join, tuple.md §4), are materialized into a
  `std::array` that an ordinary range-based `for` iterates — so `break`/
  `continue`/`return` in the body behave as in any other loop.

  See `src/codegen/emit_source.cpp`'s `emit_for` for the actual lowering
  decision tree.

The worked example immediately below is the *fast-path* rationale/shape
(accurate for `list[T]`'s internal member `begin()`/`end()`), not the
general case.

## 1a. Zero-overhead loops (`for x in list:`) — fast-path detail

A `for` over a `list` follows CPython's list iterator: it is index-based against
the *live* list, so items appended inside the body are visited, removing items
ends or shifts the iteration, and rebinding the source name does not retarget
it (the loop pins the list object it started with). The general shape re-reads
the length on every iteration and reads each element through `getitem`:

```cpp
auto&& __list_src = items;
for (int64_t __li = 0; __li < NatPy::rt::natpy_len(__list_src); ++__li) {
    int64_t item = __list_src->getitem(__li);
    ...
}
```

When the body provably cannot change any list — the conservative `LoopBodyScan`
allowlist of the refcount-elision pass (no call that could, no subscript store,
no `yield`, no store that drops an object whose class could have a `__del__`;
[refcount-elision.md](../04-compiler-internals/refcount-elision.md)
Phase 3b) — the loop is *frozen*: the storage's start and the length are read
once, before the first iteration, and every element below that length is read
in place, with no index normalization and no bounds check. The observable
behavior is the same, since nothing in the body can change either; what changes
is that the C++ compiler is left a plain counted loop over contiguous storage —
under the default SGCL backend the storage pointer and the length sit behind a
GC cell (an atomic word) that it would otherwise reload on every iteration. A
loop over a `list` of `@value_type` records or of `float`s compiles to the same
four-instruction loop a C array gives:

```python
def total_hp(items: list[Enemy]) -> float:   # Enemy is a @value_type
    total = 0.0
    for e in items:
        total += e.hp
    return total
```

```cpp
// C++ (emitted)
for (Enemy e : *items) {
    total = total + e.hp;
}
```

A reference-element loop whose target is only dereferenced is additionally a
*loop cursor* (`T* x = __e.get();`, no handle copy per element).
`-fno-refcount-opt` disables both, leaving the general shape.

The same reasoning covers **index loops**. A `for` over `range(...)` (or over a list) whose body cannot change any
list is a *frozen region* (refcount-elision.md Phase 3c): each list local or parameter it indexes has its storage
and length read once, in a block around the loop, and `L[k]` reads that storage. When `k` is a range-loop
variable provably in `[0, len(L))` — `range(n)` / `range(i + 1, n)` with `n = len(L)` just before the loop, or
`range(len(L))` — the read has no normalization and no bounds check; otherwise it is checked against the hoisted
length, raising the same `IndexError`. A local bound as `x = L[k]` and only dereferenced inside the loop holds
the element's raw pointer:

```python
n = len(bodies)
for i in range(n):
    bi = bodies[i]
    for j in range(i + 1, n):
        bj = bodies[j]
        bj.vx += (bi.x - bj.x) * bi.mass
```

```cpp
// C++ (emitted)
int64_t n = static_cast<int64_t>(bodies->len());
{
    const auto __lb_bodies = bodies->natpy_cbegin();
    [[maybe_unused]] const size_t __ln_bodies = bodies->len();
    for (int64_t i = 0; i < n; ++i) {
        Body* bi = __lb_bodies[i].get();
        for (int64_t j = i + 1; j < n; ++j) {
            Body* bj = __lb_bodies[j].get();
            bj->vx = bj->vx + (bi->x - bj->x) * bi->mass;
        }
    }
}
```

The loop counts with the Python variable itself. When the body or the `else:` may rebind it (`i += 1`, a nested
`for i`, a walrus), or it outlives the loop, the loop counts with a variable of its own and assigns the Python one at
the top of each iteration. Its stop is read once (`i = 0, __rstop = f(); i < __rstop`) unless it is a literal or a
local nothing in the loop assigns.

**`enumerate(xs)` and `zip(xs, ys)`** over lists whose items the target takes apart into names (`for i, x in enumerate(xs)`) read
the live lists by index, in a `for` statement and in a comprehension, with neither a generator nor a tuple per item
(`emit_for_indexed`).

## 1b. Unpacking loop targets (`for k, v in <iterable>:`)

A `for` statement's target may be any assignment target: a bare name, an
attribute or subscript, or a `Tuple`/`List` of targets nested to any depth,
with at most one starred element per level
(`for i, (name, value) in enumerate(zip(names, values)):`,
`for (lo, hi), *rest in rows:`). The loop binds each item to the target
exactly as the assignment `target = item` would
([tuple.md](../02-runtime-library/tuple.md) §4a) — this is a pure
*target-binding* rule layered on top of §1's lowering decision tree, not a
second iteration mechanism: whichever of §1's paths applies to the iterable is
used unchanged, and when the target is not a bare name the per-item variable
it binds gets a fresh compiler-internal name (`__item<N>`), unpacked into the
target at the top of the loop body, ahead of the user's own statements:

```python
d: dict[str, int] = dict()
for k, v in d.items():
    consume(k, v)
```

```cpp
// dict.items() is an ItemsView[K, V] -> §1's general/abstract protocol path.
// (A body that cannot change the dict reads its entries in place instead: refcount-elision.md, Phase 3h.)
{
    auto&& __iter_src = d->items();
    auto __it = __iter_src->__iter__();
    while (__it->__next__()) {
        std::tuple<Ref<builtins::str>, int64_t> __item0 = __it->__value__();
        auto __unpack1 = __item0;
        Ref<str> k = std::get<0>(__unpack1);
        int64_t v = std::get<1>(__unpack1);
        consume(k, v);
    }
}
```

Each name is statically typed as the value it receives, level by level:

- A fixed `tuple[T0, ..., Tn]` item gives each target its own slot's type,
  read through `std::get<I>` — the accessor a literal `record[0]` subscript
  lowers to (tuple.md §4) — with the arity checked at compile time (a
  starred target makes it a minimum).
- A runtime-sized item — `tuple[T, ...]`, `list[T]` or any other
  `Sequence[T]` — gives every target `T`; its length is checked when the
  loop runs, raising CPython's own `ValueError` (`too many values to unpack
  (expected 2, got 3)`), and slots are read through `getitem`/`__getitem__`.
- A starred target (`*rest`) always binds a fresh `list[...]` of whatever
  the other targets leave — the join of those slots' types for a fixed tuple
  (tuple.md §4), `T` for a sequence.

A name the target binds is the enclosing function's own variable, exactly as
in CPython: a pre-declared `i: int` is assigned by `for i, (a, b) in ...:`,
not shadowed, and keeps the last item's value after the loop.

A name that the same target binds more than once (`for _, _ in pairs`, `a, _, _ = row`) takes the
value of its last occurrence, as in CPython. The earlier occurrences bind nothing and emit no C++, so a
repeated name never redeclares the C++ variable.

**The wildcard `_`.** In a function that never reads (or deletes) `_` anywhere in its body, a `_` in a
tuple/list target is a pure wildcard: it binds nothing, is not typed against its slot and emits no C++,
so it can repeat and take a different type at each use (`a, _ = (1, "x")`, then `b, _ = (2, 2.5)`).
Nothing can observe the difference from CPython, which binds it. As soon as the function reads `_`
(`return first + _`, a nested function or comprehension that mentions it), `_` is an ordinary variable
and a `_` in a target binds it like any other name -- the last slot wins, the usual type rules apply
(`_ = 5` followed by `a, _ = (1, "x")` is the usual "incompatible type" diagnostic), and a read before
every path bound it is the usual `possibly unbound`. The decision is made per function from the syntax;
it does not depend on where the read is.

**Comprehension** targets (§4) follow the identical rules — nested, starred,
over any of §1's iteration paths (`[v for k, (v, w) in d.items()]`) — except
that their names are always fresh declarations scoped to the comprehension
itself, never a write to a same-named variable of the enclosing function
(Python 3 comprehension scoping). An attribute or subscript is not a valid
comprehension target.

Compile-time errors rather than silent miscompiles:

- A fixed tuple item whose arity doesn't match the target count (or is
  smaller than the non-starred targets, with a star).
- More than one starred element at one level.
- A `for` target that a parameter or an earlier binding of an enclosing block
  already declared, whose type cannot hold the items (`def f(x: int): for x in
  ["a"]: ...`). Loops that merely reuse a name (`for x in [1]: ...` then
  `for x in ["a"]: ...`) each have a variable of their own.
- An item that is neither a tuple nor a sequence (a `set`, a generator, a
  `str`), or one that may be `None` and isn't narrowed non-null: there is no
  index to read its slots back through.

## 1c. Iteration order of `dict`, `set` and `frozenset`

A `for` over a `dict` (its keys, or `.keys()`/`.values()`/`.items()`) or a `set`/`frozenset`
visits the entries in the hash table's bucket order, **not in insertion order** as CPython's
`dict` does, and that order differs between the `--no-gc` and the default memory-model backend,
between runs for `str` keys, and after a rehash. The same goes for `list(d)`, `str(d)`,
`json.dumps(d)` and anything else that walks the entries. A program that only looks things up,
tests membership or compares two containers is unaffected; one whose output, saved file, hash or
test expectation comes from such a loop is not, and CPython hides that difference because its
`dict` order happens to be stable. Write the order down where it matters: loop over
`sorted(d)` / `sorted(d.items())` / `sorted(s)` (the elements need `<`), keep a `list` when
the order is the data, or use `collections.OrderedDict` for a mapping that remembers insertion
order. The full rule and its reasons are in
[collections.md](../02-runtime-library/collections.md).

## 2. Lambdas and closures

Python lambdas and nested functions capture outer variables **by reference
(by cell)**: if a variable changes after the closure is created — from
either side, the enclosing scope mutating it later or the closure itself
mutating it via `nonlocal` — the other side sees the updated value.

**NatPy deliberately deviates from this.** Closures capture every referenced
outer name **by value only** (`[=]`), taking a snapshot at closure-creation
time; there is no cell-wrapper mechanism and none is planned. This is a
permanent, stated divergence from CPython's shared-cell semantics, not a
temporary v1 gap — it avoids the heap-cell indirection and reference-cycle
risk a general cell-promotion mechanism would add for the common case (the
overwhelming majority of closures only *read* captured state).

Because copy-capture cannot honor cell semantics, **the compiler rejects any
program that would observably depend on shared-cell mutation, at compile
time, with a diagnostic** — it never silently miscompiles a mutate-after-
capture pattern into a divergent-but-running program. Concretely, this is a
compile-time error:

- A nested closure body assigns to a captured outer name via `nonlocal`
  (the closure attempting to mutate the *outer* scope's variable through its
  copy).
- The enclosing scope reassigns or otherwise mutates a captured name at any
  point *after* a closure that captured it was created, in a nested block
  (`if c: a = 3`) too (the outer scope
  mutating a name the closure already snapshotted, where Python would make
  that mutation visible through the closure and NatPy's copy cannot).

- A closure created inside a `for`/`while` loop or a comprehension captures a
  name that loop rebinds -- its target, or any name assigned in its body: the
  next iteration rebinds it after the closure was created, so CPython's
  closure would see a later iteration's value (the well-known late-binding
  behavior) where NatPy's copy keeps the creation-time one. A `key=`
  function (`sorted(xs, key=lambda v: v + offset)`), which the call consumes
  on the spot, is exempt, and so is `functools.partial(f, i)`: it takes the
  bound values when it is called, in CPython too, so later iterations cannot
  change them. Pass the value as an argument instead (`functools.partial`, or
  a factory function returning the closure).

**A closure keeps `self` alive**, as CPython's does. A lambda or nested `def`
that reads `self` captures an owning handle and goes through it
(`[=, __natpy_self = natpy_self_ref(this)]`; in a `@value_type`, which has no
identity, a copy: `[=, *this]`), so it may be returned, stored or handed to
another thread after the last other reference to the object is gone. Only a
closure proven not to outlive the call that creates it -- invoked on the spot,
bound to a local that is only called, or the `key=` of `sorted`/`min`/`max`/
`list.sort` ([refcount-elision.md "Escape helper"](../04-compiler-internals/refcount-elision.md))
-- reads the frame's own `this`, at no cost. An object that stores a closure
over itself is a reference cycle, which `--no-gc` never frees
([memory-model.md "Why SGCL by default"](../01-type-system/memory-model.md)).

A closure that only *reads* captured outer state, and is never followed by a
mutation of that state, is unaffected and lowers exactly as shown below.

```python
# Python (NatPy source)
from typing import Callable

def make_adder(x: int) -> Callable[[int], int]:
    # 'x' is read-only from the closure's perspective — safe to copy-capture.
    return lambda y: x + y
```

```cpp
// C++ (emitted)
NatPy::rt::Function<int64_t(int64_t)> make_adder(int64_t x) {
    // Capture BY VALUE [=]: a snapshot of 'x' at closure-creation time.
    // Safe here because 'x' is never mutated after this point.
    return [=](int64_t y) -> int64_t {
        return x + y;
    };
}
```

```python
# Python (NatPy source) — rejected at compile time
def make_counter() -> Callable[[], int]:
    count = 0
    def increment() -> int:
        nonlocal count
        count += 1          # mutates the outer scope through the closure
        return count
    return increment
```

The `nonlocal count` assignment above requires shared-cell semantics that
copy-capture cannot provide, so the compiler reports a diagnostic (e.g.
"closures cannot mutate a captured outer variable — NatPy closures capture
by value") rather than emitting code that only reads the copy.

Note the typing was inferred because of the return type of the make_adder function.
Targets is what allow the compiler to infer signature of the lambda. Where nothing else is the target, the value the
lambda is an alternative to is: the other branch of a ternary or `or` (`fn if c else (lambda v: v)`, also inside displays),
the items `next(it, default)` reads, another argument of the same type parameter (`pick(fn, lambda v: v)`).

A lambda bound to a name without an annotation (`split = lambda s: [c.strip() for c in s.split(",")]`) has no target: its
C++ parameters are `auto`, and its body is typed with the argument types the calls of that name agree on
(`called_lambda_params_`, `checker.cpp`), so that the list it builds is a `list[str]`. A parameter that gets several types
(`twice(2)`, `twice("a")`) stays untyped.

A lambda called where it stands (`(lambda s, t: s - t)(5, t=1)`), or returned by the call of another
(`(lambda s: lambda t: s + t)(1)(2)`), takes its parameters' types from that call's arguments in the same way, and binds
keywords by parameter name, as does a call of a lambda bound to a name without an annotation. Only one called where it
stands may have defaults, and those are literals: anything longer-lived needs a nested `def`.

### 2a. Nested function definitions (`def` inside `def`)

A `def` nested inside another `def` (as opposed to a `lambda`) lowers the same
way: a local, `[=]`-capturing closure bound to a `NatPy::rt::Function`-typed
variable (the `Callable` representation, `natpy_rt/function.h`), declared at the point of the nested `def` in program order so a call
later in the enclosing body resolves to it like any other local `Callable`.
Unlike a `lambda`, a nested `def`'s parameters (each needs an annotation) and return are explicitly
annotated in source, so its C++ signature is rendered directly from those
annotations rather than inferred from an assignment/return target.

```python
# Python (NatPy source)
def make_total(base: int) -> int:
    def add_base(y: int) -> int:
        return base + y

    return add_base(10)
```

```cpp
// C++ (emitted)
int64_t make_total(int64_t base) {
    NatPy::rt::Function<int64_t(const int64_t&)> add_base = [=](const int64_t& y) -> int64_t {
        return (base + y);
    };
    return add_base(10);
}
```

**Defaults, keyword-only parameters and calls.** The `Function` takes
every parameter positionally, keyword-only ones last. A default is evaluated
once, where the `def` runs (as in CPython), into a holder the enclosing body
declares at its top -- a `std::optional` of the parameter's type, so the
`def` may sit in any block -- and a call of the `def` by its name is bound by
parameter: positional arguments in order, keywords by name, an omitted
parameter passing its holder. An unexpected, repeated or missing argument is a
compile error:

```python
def outer(n: int) -> int:
    def inner(a: int = 1, *, b: int = n) -> int:
        return a + b

    return inner(b=3)
```

```cpp
std::optional<int64_t> __natpy_def1_a;
std::optional<int64_t> __natpy_def1_b;
__natpy_def1_a.emplace(INT64_C(1));
__natpy_def1_b.emplace(n);
NatPy::rt::Function<int64_t(const int64_t&, const int64_t&)> inner = [=](const int64_t& a, const int64_t& b) -> int64_t {
    return (a + b);
};
return inner(*__natpy_def1_a, INT64_C(3));
```

A nested `def` is a local like any other: it is hoisted out of the block it
sits in when read after it, it shadows a module function of the same name, it
cannot rebind a local of another type (a parameter of the same name), and a
`def` counts as a reassignment for the closure-capture rules of §2 (after a
closure captured the name, or under `nonlocal`). A name may be rebound
(assigned, or defined again) in its scope, but then no
call may bind keywords or take defaults through it -- in a loop even a call
written before the rebinding could run after it -- so that combination is a
compile error. A nested `def` with a keyword-only parameter has no positional
`Callable` signature and cannot be passed as a value (wrap it in a lambda), and
`*args`/`**kwargs` are rejected on any nested `def` (a `Function` has a
fixed arity). A call through any other `Callable` value -- a parameter, a
lambda bound to a local, a rebound name -- takes exactly its positional
arguments: keywords and `*` spreads are compile errors, where CPython would
accept keywords for a function whose parameters carry those names.

**A self-recursive nested `def` or lambda (one that calls itself) is a
compile-time error.** The `[=]` by-value capture would copy the
`Function` variable into the closure *before* it finishes initializing
— ill-defined for a self-referential capture. Rather than special-case a
`[&]` self-capture (which would reintroduce the dangling-reference risk
by-value capture exists to avoid) or a two-step declare-then-assign
emission, NatPy takes the same "reject at compile time, never silently
miscompile" stance as §2's mutate-after-capture restriction: a nested `def`
or lambda that references its own name from within its own body is
diagnosed and rejected, not lowered. Ordinary (non-nested, module- or
class-level) recursive functions are unaffected — this restriction applies
only to closures captured into a `Function` local.

**A nested `def` cannot declare `global x` when an enclosing function also
binds `x`** (a parameter or a local): a name inside the closure resolves to the
enclosing binding before the module variable, so CPython's meaning (the
closure reads and assigns the module variable) cannot be kept, and the
closure would silently capture the enclosing value instead. It is a
compile-time error (`declares 'x' global, but an enclosing function also binds
'x'`); a `global` of a name no enclosing function binds is fine.

**Interaction with refcount elision.** By-value capture into a nested
`def`/lambda counts as an *escape* for the S5.5 ownership analysis
([refcount-elision.md](../04-compiler-internals/refcount-elision.md))
unless the closure value itself provably does not outlive the current
frame: immediately invoked (`(lambda: ...)()`, never bound to a name),
bound to a local whose every other use is a call (`f = lambda: ...; f()`),
or a `key=` / predicate lambda passed to a synchronous stdlib higher-order
function (`sorted` / `min` / `max` / `map` / `filter` / `any` / `all` /
`reduce` / `list.sort`). In each of those cases the capture is walked in
place and stays elision-eligible — move/cursor for the captured local, and
(for a lambda specifically; a nested `def`'s capture reads are coarser and
do not currently earn one) a borrowed `T*` parameter too. A closure that is
returned, stored in a field/global/container, passed to
`threading.Thread(target=...)` / `functools.partial` / other callback
registration, or itself captured by an escaping closure, is still treated
conservatively as a frame escape. Cursors and borrowed parameters are
likewise disabled in a generator body, since a borrow into the coroutine
frame can dangle after a `co_yield` suspension.

## 3. Generators (`yield`)

A Python generator function (any `def` containing a `yield`) lowers to a
**C++20 coroutine**: the emitted function returns a compiler-synthesized
`GeneratorImpl<T>` type (`runtime/include/natpy_rt/generator.h`) built on
`co_yield`/`co_await`, rather than materializing its results eagerly into a
collection. This gives full generator semantics, including infinite
generators (`itertools.count()`-shaped functions) and generators that are
stored or passed around before being driven.

`GeneratorImpl<T>` (not `Generator<T>`) is the name deliberately: a C++20
coroutine's own return type must itself carry the `promise_type` machinery
this lowering targets, so it can never directly be a `Ref<...>`-boxed,
vtable-bearing interface type — `GeneratorImpl<T>` is what an *ordinary*
generator function/method (one not overriding anything) returns, unwrapped,
for zero heap allocation. `natpy_stdlib/builtins.py`'s `Generator[T]` is a
*different*, Python-visible class (a real, compiled `Iterator[T]`) that
wraps one `GeneratorImpl<T>` via the class-body `__emit_cpp__` mechanism
(`04-compiler-internals/cpp-glue.md`) — only used when a generator-shaped
method overrides an `Iterable[T]`/`Iterator[T]`-shaped base method; see this
section's own "Connection to `typing.Iterable[T]`/`Iterator[T]`" paragraph
below and `01-type-system/generics.md` for the full split.

```python
# Python (NatPy source)
from typing import Iterator

def count_from(start: int) -> Iterator[int]:
    n = start
    while True:
        yield n
        n += 1
```

```cpp
// C++ (emitted) — GeneratorImpl<T> wraps a coroutine handle and satisfies the
// same begin()/end() iteration surface as List<T> (see §1).
GeneratorImpl<int64_t> count_from(int64_t start) {
    int64_t n = start;
    while (true) {
        co_yield n;
        n += 1;
    }
}
```

`GeneratorImpl<T>`'s iterator drives the coroutine one `co_yield` at a time, so
`for x in count_from(0):` consumes it lazily like CPython does. `return` inside
a generator ends iteration (maps to a plain `co_return;`); `StopIteration` is
never constructed explicitly — it is the coroutine's implicit completion.

**Detection.** A `def`'s generator-ness (`FunctionSig::is_generator`,
`frontend/outline.h`) is decided once, during S2 outline extraction
(`extract_function_sig` in outline.cpp): a generic recursive walk of the
function's own `body` looking for a `Yield`/`YieldFrom` AST node anywhere,
including nested inside `if`/`while`/`for`/`try`, but stopping at (not
descending into) a further-nested `def`/`AsyncFunctionDef`/`lambda` — a
nested function's own `yield` makes *that* function a generator, not the
enclosing one. This threads through S4 (`ResolvedFunction::is_generator` +
`element_type`, interface.cpp's `set_element_type`: the element type T is
that of the declared `Iterator[T]` or `Iterable[T]`, which may be written
through a type alias or as `Iterator[T] | None`, and `object` under a bare
`Iterator`, `-> object` or no annotation; a generator declared to return
anything else is a compile error) to S6 codegen: the shared `render_return_type` helper
(emit_header.cpp, reused by emit_source.cpp) substitutes `GeneratorImpl<T>` for
the function's ordinary computed return type whenever `is_generator` is
set, and `emit_source.cpp`'s statement emitter lowers a bare-statement
`yield <expr>` (sema/checker.cpp's `check_stmt` produces a `TypedNodeKind::
Yield` node for it) to `co_yield <expr>;`, and every `return` inside the
generator's own body to `co_return;` (see the scope note below). A call to
a generator function types as its *element* type T with a
`ResolvedType::is_generator` marker set (types.h) — covering both "driven
immediately" (`for x in count_from(0):`, where the range-based `for`
statement itself lifetime-extends the call's temporary `GeneratorImpl<T>` for
the loop's duration) and "stored first" (`totals = running_totals(...)`, an
unannotated local, driven later) — so codegen's `cpp_storage_type` renders
that marker as `GeneratorImpl<T>` rather than the ordinary
`Ref<T>`/`std::optional<T>` wrapping any other Reference/Value type would
get.

**Scope gaps (explicit, not oversights).** This implementation covers only
the "plain production" half of Python's generator protocol:

- **No `.send()`/two-way communication.** `yield` is only supported as a
  bare statement (`yield <expr>`, CPython's own `Expr(value=Yield(...))`
  shape); using its value (`x = yield y`, a call argument, ...) is a
  compile-time error. `GeneratorImpl<T>`'s `promise_type` (generator.h) has no
  `.send()`-shaped resume-with-a-value entry point at all.
- **`x in gen` is a compile-time error**: a generator has no `__contains__`. `any(x == y for y in gen)` tests its items.
- **`yield from` is statement-form only.** `yield from E` as a bare
  statement is lowered at the AST level (`frontend/desugar_yield_from.cpp`,
  run right after `with` desugaring and before S4/S5) to
  `for __yield_from_N in E: yield __yield_from_N`, so it accepts exactly what
  `for` accepts and reuses the ordinary `yield` typing/boxing path; since
  generators have no `.send()`/`.throw()`, this is observably identical to
  CPython's delegation. Using its *value* (`x = yield from g()`, i.e. the
  delegated generator's `return` value) is a compile-time error, consistent
  with the dropped `StopIteration(value)` payload below.
- **No `StopIteration(value)` payload.** A `return value` inside a
  generator is still type-checked (against the element type T, exactly
  like an ordinary `return` would be against a function's declared return
  type) but its value is dropped at emission — every generator `return`,
  with or without a value, lowers to a bare `co_return;`. CPython surfaces
  a `return value`'s value as `StopIteration(value).value`; NatPy
  generators never raise/construct a `StopIteration` at all (matching this
  section's own "never constructed explicitly" framing above).
- **A nested `def`/`lambda` cannot itself be a generator** — diagnosed at
  compile time (sema/checker.cpp's `check_nested_functiondef`). A nested
  def's own closure-capture lowering (§2a above) produces a
  `Function`-typed local straight from raw AST, with no
  `ResolvedFunction`/`ResolvedInterface` entry of its own for the
  `GeneratorImpl<T>` return-type substitution to attach to; not exercised by
  anything and not built.

**Connection to `typing.Iterable[T]`/`Iterator[T]`** (see
`natpy_stdlib/builtins.py`'s own `Iterable[T]`/`Iterator[T]` doc comments
for the full reasoning): a user class's `def __iter__(self) -> Iterator[T]:`
that is itself a generator is a real, independently callable producer of T,
consumed via `for x in some_instance.__iter__():` — a real, covariant
override when `__iter__` is the method being overridden specifically (see
this doc's `GeneratorImpl<T>` paragraph above and `01-type-system/
generics.md`), so it also works through a genuinely polymorphic
`Iterable[T]`/`Iterator[T]`-typed reference. A *bare* `for x
in some_instance:` (implicit `__iter__` dispatch straight off `some_instance`
itself, without the explicit `.__iter__()` call) is still explicitly not
implemented, independent of the above; it would need either per-instance generator state (wrong
Python semantics — a fresh `__iter__()` call must produce an independent
generator every time) or a `begin()`/`end()` pair whose iterator keeps a
`std::shared_ptr<GeneratorImpl<T>>` alive for as long as any copy exists (the
naive "call `__iter__()` inside `begin()`" shape leaves that temporary
`GeneratorImpl<T>` dangling the moment `begin()` returns, unlike the direct-
generator-call case above, which the range-based `for` statement itself
keeps alive). Neither is justified by anything that needs it yet.

**`for i in range(...):` does not go through any of this.** `range`
([05-stdlib/builtins.md §3a](../05-stdlib/builtins.md)) is a plain
`@value_type` dataclass with no `__iter__`/`Iterator[T]` involvement at
all — a direct `range(...)` call as a for-loop's iterable expression is
recognized purely by AST shape (sema/checker.cpp's `check_for`, codegen/
emit_source.cpp's `emit_for`) and lowered straight to a native C++
counting loop, bypassing both this section's `GeneratorImpl<T>` machinery and
`range`'s own value type entirely. A literal non-zero step (omitted, `2`, `-1`)
fixes the loop's direction, so it lowers to `for (int64_t i = start; i < stop; i += k)`
(`>` for a negative step) with one comparison per iteration; a variable or zero
step keeps the general `step > 0 ? i < stop : i > stop` form, evaluated per iteration.

**Deliberate deviation: a zero step does not raise.** CPython's `range(a, b, 0)` raises
`ValueError: range() arg 3 must not be zero`. NatPy's `for` lowering performs no such check: a
zero step (a literal `0`, or a variable that is `0` at run time) runs **zero iterations** and the
loop is skipped. This is on purpose, not an oversight: the loop must stay a plain counting loop
whose lowering cannot throw, so that a function containing `for i in range(...)` is still inferred
`noexcept` when nothing else in it can throw (noexcept-inference.md). Adding the `ValueError`
would turn every such caller into a `noexcept(false)` function, a cost every user of `range`
would pay for a case that is a programming error anyway. Code that relies on the `ValueError` must
validate the step itself. A stored `range` *value* with step 0 is likewise not validated at
construction: it is an **empty range** everywhere (`len` 0, no members, `r[i]` raises `IndexError`,
an empty `list(r)`, zero iterations through a `for` or a comprehension), and it never raises. The
loop header guards the variable-step form (`step > 0 ? i < stop : step < 0 && i > stop`), so a zero
step with `start > stop` cannot loop forever either.

**Deliberate deviation: the step after the last item must fit an `int`.** `for i in range(9223372036854775800,
9223372036854775807, 5)` overflows its counter where CPython stops after two items: a loop whose stop is within one step of
the 64-bit limits is undefined behavior, as any `int` overflow of the counter would be. A step of 1 or -1 has no such stop.
Testing for it would cost every stepped loop its simple form, which the vectorizer needs.

This was a deliberate choice, not an
oversight: `range(n)` is almost certainly the single most common loop
shape in real Python code, and paying a coroutine-frame allocation plus a
suspend/resume pair per iteration for it would be a real, avoidable
performance regression, not a neutral generalization — consistent with
this compiler's existing preference for a direct fast path over generic
dispatch in the hot common case (`list`'s own `begin()`/`end()` over
the `Sequence` interface's virtual dispatch). Only a *direct* `range(...)` call gets this treatment; a
`range` value stored in a variable first is still fully usable (indexing,
`len()`, `in`/`not in`), but looping over that stored variable with a bare
`for` is not supported, for the same reason a bare `for x in
some_instance:` isn't for a user class above.

### 3a. `yield` in `try` / `except` / `else` / `finally`, and generator close

`yield` (and statement `yield from`) stays legal in the `try:` body and in
`else:`. It is a compile error lexically inside `except:` or `finally:` of the
same `try`: NatPy generators never support `.throw()`/`.send()` (no way for a
consumer to inject a value or an exception), so once the exceptional path is
unwinding there is no meaningful way to resume a suspension point inside the
handling code itself -- only the existing close-on-abandon mechanism below can
ever resume past that point, and it only replays the *closing* signal, never a
real value. This check resets at every nested function boundary (a nested
`def`/lambda can never itself be a generator at all, independent of this
rule, above); a top-level generator *called* from inside an
`except:`/`finally:` is of course unaffected, since the call site's own
function is not the one suspending.

- **Close on destruction.** A generator abandoned while suspended has
  `GeneratorExit` injected on destruction (`GeneratorExitSignal`,
  `exceptions.h`) so the `finally` blocks and bare `except:` clauses around
  the suspension point run, inner to outer; a sub-generator being delegated to
  by `yield from` closes first. A bare `except:`, `except BaseException` and
  `except GeneratorExit` (alone or in a tuple) observe it, as in CPython;
  `except Exception` does not, because the signal is not a NatPy exception
  object. `except BaseException as e` / `except GeneratorExit as e` bind a fresh
  `GeneratorExit()` (`builtins.GeneratorExit`, derived from `Exception` since
  NatPy has no `BaseException` class); a bare `raise` rethrows the signal, and
  `raise e` (or any `GeneratorExit` raised while closing) ends the close
  normally, as CPython's `close()` ignores a `GeneratorExit`. Never-started and
  finished generators are not resumed. Only try-body yields of a `try` guarded
  by a `finally` or by a handler that observes the close are emitted as
  `co_yield NatPy::rt::natpy_protected_yield(e)` -- the only suspension points
  a close ever needs to resume through, since `except:`/`finally:` bodies can
  no longer suspend at all.
- **Failures while closing** cannot propagate from a destructor: an exception
  escaping the close (from a `finally` or bare `except:` running for
  `GeneratorExit`) is reported unraisable (stderr only).
- **Timing.** A raw `GeneratorImpl<T>` closes at the end of the C++ scope that
  owns it (or a `break` out of the consuming loop), or at `del g` for a local,
  which drops the last reference as in CPython; a boxed `Generator[T]`
  closes when its `Ref` dies (`--no-gc`) or when SGCL collects it, possibly on
  the collector thread, like `__del__`.
- A generator call passed straight to an `Iterator[T]` (or `Iterator[T] | None`)
  parameter is wrapped as an `Iterator[T]`, and to any other `Iterable`-shaped
  parameter as an `Iterable[T]`.

## 4. Comprehensions (list / dict / set)

A comprehension lowers to the loops a user would write by hand: one `for` per clause (§1), one `if` per condition, and
an `append` (list), `setitem` (dict) or `insert_item` (set) at the innermost level. They are plain statements, written
ahead of the statement that uses the comprehension:

```python
# Python (NatPy source)
squares: list[int] = [v * v for v in values if v % 2 == 0]
show([v * v for v in values])
```

```cpp
// C++ (emitted)
rt::Ref<list<int64_t>> squares = rt::natpy_make_ref<list<int64_t>>();
for (int64_t v : *values) {
    if (rt::natpy_imod(v, 2) == 0) {
        squares->append(rt::natpy_imul(v, v));
    }
}
{
    auto __result0 = rt::natpy_make_ref<list<int64_t>>();
    rt::natpy_reserve_items(*__result0, 0, rt::natpy_len(values));
    for (int64_t v : *values) {
        __result0->append(rt::natpy_imul(v, v));
    }
    show(__result0);
}
```

A declaration whose whole value is the comprehension fills its own variable. Elsewhere the collection is a local, whose
block ends with the statement so that it is released there. Where no statement can precede the expression -- the right
operand of an `and`, a branch of a conditional expression, a `while` test, after an operand that must run first -- the
same loops go into an immediately invoked lambda (§5, "Statements ahead of an expression").

A list comprehension with one `for` clause and no `if`, over a `range` that steps by 1 or a builtin
container, first makes room for its items (`natpy_reserve_items`, `natpy_rt/collections.h`). The
size is a hint: the reservation is capped at 1024 items, so a huge `range` left early costs nothing.

**Scoping.** Unlike a bare `for` statement (which leaks its target into the
enclosing function scope, both in real Python and by this checker's own
convention — see §1/checker.cpp's `check_for`), a comprehension's loop
variable is scoped to the comprehension alone in real Python 3. The checker
gives a comprehension its own pushed/popped scope (unlike `check_for`) so a
generator's target is never visible in the enclosing function's symbol table
after the comprehension; the C++ loop variable has the same scope, the loop's own block, so a comprehension that shadows
an already-declared outer name of the same spelling never collides with it.

**Multiple `for`/`if` clauses.** CPython evaluates a comprehension's clauses
left to right as nested loops/guards (`[expr for a in A for b in B if cond]`
is `for a in A: for b in B: if cond: yield expr`); the lowering nests C++ `for`
loops and `if` guards in the same left-to-right order, one level per clause.

**Element type inference.** The built collection's element type is inferred
from the annotated target (`squares: list[int] = [...]`) when present, same
as any other annotated assignment (§ AnnAssign in the checker); with no
annotation, it is inferred from the comprehension's own result expression's
type, the same rule a bare `list()`/`dict()`/`set()` call's element type would
need were an initializer's type ever ambiguous.

**Sources a clause changes.** A comprehension whose condition or element can change the list it iterates reads it live,
as CPython does (`[ys.append(y) for y in ys if len(ys) < 6]` visits the new items); any other reads its items in place
([refcount-elision.md](../04-compiler-internals/refcount-elision.md), Phase 3h).

**Generators a closure reads.** `rng = nums()` read by a lambda, a nested `def` or a `partial(...)` is an `Iterator[T]`
object, which they share.

**Generator expressions.** Outside the calls of §4a, `(expr for ...)` is built eagerly as a list, but the
program may use it only where an `Iterable[T]` is accepted: passing it (or a local
bound to it) to a `list[T]`/`set[T]`/`dict[K, V]`/`tuple`/`str`/`bytes` slot is a
compile error ("a generator expression ... is not assignable"), as it would be for
a real generator. A variable bound to one, and an `Iterator[T]` slot given one, hold an iterator over that list, which is
exhausted as CPython's is. An `Iterable[T]` parameter given one directly takes the list itself, so a function that iterates
it twice gets the items again. So does a method (`s.update(h for h in xs)`): the items are all made before it takes the first
one, a deliberate deviation that only shows where making an item and taking one affect each other -- a list is cheaper than a
coroutine.

### 4a. Comprehensions consumed by a call

A comprehension written as the argument of `any`, `all`, `sum`, `min`, `max` or `str.join` builds no list: the loops
feed each element to the result (`emit_fused_comprehension`). `next(x for x in xs if ...)`, with a default or without, is
such a loop too, left at its first item. `set(...)` and `frozenset(...)` of a generator expression fill the set in the
loops themselves (`emit_set_in_loops`).

```python
# Python (NatPy source)
total = sum(o.price * o.count for o in orders if o.open)
```

```cpp
// C++ (emitted)
int64_t total = 0;
for (const rt::Ref<Order>& o : *orders) {
    if (o->open) {
        total = rt::natpy_iadd(total, rt::natpy_imul(o->price, o->count));
    }
}
```

- `any` and `all` over a generator expression return at the deciding element, so the later ones are never evaluated.
  Over a list display (`any([...])`) CPython evaluates them all first, and so does NatPy.
- `sum` of `float`s adds them in order, without CPython's compensation ([operators-dunders.md §5](operators-dunders.md)).
- `min` and `max` keep the first of equal elements and raise CPython's `ValueError` when there is none. With a `key`, a
  `default` or `start` of another type than the items, or a list display of elements with a user `__lt__`, the call runs
  over the list.
- The other arguments of `sum`, `min`, `max` and `next` (a start, a key, a default) are evaluated where CPython evaluates
  them: after the outermost iterable of the generator expression and its `__iter__`, before the first item
  (`hold_before_items`). What the iterable only reads (`self.items`, `range(self.n)`) is held in a local where one of
  those arguments has effects, so the loop runs over what was there before them. A list display is evaluated whole first.
- `sep.join(...)` appends to one buffer; an f-string element is added piece by piece, never built as a `str`.

**Displays.** A list display whose items one expression or loop uses up builds no list either, whatever its items are
(`fits_array`: up to 64 of them, none starred nor awaited). They are evaluated in order, all before the first use, into a
`std::array` nothing else can reach, so the loop reads each where it lies:

```cpp
for (int64_t& t : std::array<int64_t, 3>{a, b, INT64_C(7)}) { ... }          // for t in [a, b, 7]:
int64_t n = rt::natpy_sum_of(std::array<int64_t, 2>{a, b});                  // n = sum([a, b])
```

- `for t in [...]` (not a comprehension's clause), and `sum`, `min`, `max`, `any`, `all` of a display alone, with no
  `key`, `default` or start (`natpy_rt/fold.h`), and `len`.
- `x, y = [a, b]` that declares both names is one declaration each, as `x, y = a, b` is.

The callee must be the builtin itself, not a name that shadows it.

## 5. Function-scoped locals, the walrus, and `else:` clauses

A walrus whose value is a bare plain function name (`(f := handler)(x)`) binds `f`
as that function's `Callable[[P...], R]`; `return None` in a `-> None` function is
a plain `return`; and `x is None` over a call or other non-name operand still
evaluates the operand (a `-> None` call is `None`, a non-nullable result never is).

Python's `if`/`for`/`while`/`try`/`with` never open a new variable scope — a
local is bound once per *function* — while every C++ `{ }` does. The emitter
opens one C++ block per Python suite, so where each local's C++ declaration
goes is decided up front, per function body (and per nested `def` body), by
`src/codegen/local_decl_plan.{h,cpp}`:

- A statement-level CFG (exception edges from every statement inside a `try`
  body to its handlers/`finally` included) is built over the body, and
  reaching definitions tie each local's bindings and reads into **webs** —
  one per independent value of that name. Two unrelated reuses of one name
  (`for item in a: ...` then `for item in b: ...`) are separate webs and keep
  their own, narrowly scoped declarations.
- A web whose first binding is a plain assignment (or a `for` target) sitting
  directly in the innermost block enclosing every one of its uses is declared
  at that binding, exactly as before (`T x = value;`).
- Every other web gets an initializer-less declaration right before the first
  statement of that innermost enclosing block that touches it, lifted out of
  any loop whose back edge would otherwise reset a value still live at the top
  of the loop (a value carried from one iteration to the next), and out of the `else` that holds the next case of
  a `match`, so that the cases stay one flat chain of `else if`:

```python
# Python (NatPy source)
def scaled(flag: bool) -> float:
    if flag:
        x = 1.0
    else:
        x = 3.0
    x = x * 10
    return x
```

```cpp
// C++ (emitted)
double scaled(bool flag) {
    double x{};
    if (flag) {
        x = 1.0;
    } else {
        x = 3.0;
    }
    x = (x * INT64_C(10));
    return x;
}
```

The same mechanism covers a local first assigned in both arms of an
`if`/`elif`/`else` or `try`/`except`, a loop target or loop-body local read
after the loop, a local captured by a nested `def`/lambda after the branches
that assign it, and a bare `x: T` annotation (which binds nothing at runtime,
so it no longer decides the declaration's position by itself). A later
same-name binding in an inner scope of its own — a comprehension target, a
lambda or nested-`def` parameter — shadows the outer local without inheriting
any of its per-name state (deferred storage, narrowing shadows).

**Deferred storage.** A local declared ahead of its first assignment needs a
C++ type with a usable empty state. Primitives, `T | None` slots and
`Callable` default-construct; a `Ref<T>` (whose default constructor is
deleted, [nullability.md](../01-type-system/nullability.md)) is held as
`NullableRef<T>`, and any other type — a `@value_type` class, a tuple, a type
parameter — as `std::optional<T>`. Writes need no special handling; every
read unwraps (`.unwrap()` / `.value()`). This is sound because the definite-assignment
analysis (below) rejects a read that some path reaches unassigned, so the
unwrap never observes the empty state.

**Walrus (`:=`).** A walrus target is an ordinary function-scoped local
(declared by the plan like any other), and every walrus occurrence lowers to
a C++ assignment expression, `(x = value)`, at its own textual position — so
its right-hand side is evaluated exactly once, from any statement: an
`if`/`elif`/`while`/`assert` test (re-evaluated per iteration for `while`),
an `and`-chain conjunct (which narrows the target for later conjuncts and the
body, like `x is not None` would), an expression statement, an assignment or
`return` value, a call argument, a comprehension condition (binding the
enclosing function's local, PEP 572), a nested walrus. Outside a function it is a compile error: it would bind a module
variable, and those are declared with their type. A walrus inside an `__init__`
needs no special handling: `__init__` is an ordinary method body
([classes-inheritance.md §4a](../01-type-system/classes-inheritance.md)), and
a `super().__init__()` argument is an ordinary call argument.

```python
# Python (NatPy source)
if (val := self.next_value()) is not None:
    return val
```

```cpp
// C++ (emitted)
std::optional<int64_t> val{};
if ((val = this->next_value()).has_value()) {
    int64_t val__narrowed = val.value();
    return val__narrowed;
}
```

**Chained assignment.** `a = b = value` evaluates `value` once and binds that
one object to every target, left to right: the value goes into a local
(`auto __chain_valueN = value;`) that each target copies and the last one
takes by move. (Each target used to re-evaluate the value text: two objects
from `a = b = Box()` or `self.x = y = self.f() or [...]`, and a null second
target when the value was a local's last use, moved twice.) A constant needs
no local.

A walrus whose target is declared `T | None` but whose value is a plain `T`
has the value's type: `got = (cur := part)` reads the assignment back through
`NatPy::rt::natpy_unwrap(...)` (`TypedAnnotations::walrus_unwrap`).

**Walrus and evaluation order.** CPython evaluates a call's callee (for a
method, the bound method holding the receiver) before its arguments, and an
operand before the operands to its right, and whatever it has evaluated stays
referenced until it is used. In `cur.merge(cur := b)` the bound method keeps
the old `cur` alive while `merge` runs; the C++ `cur->merge((cur = b))` holds
only a raw `this`, so the assignment released the old object mid-call (a
use-after-free under `--no-gc`; under the GC the raw `this` is not a root).
The same full-expression hazard reaches every value evaluated from the old
binding before the walrus runs: a borrowed `T*` argument (`f(x, x := y)`), the
base of an attribute or subscript receiver (`h.part.merge((h := g).part)`).

- **The old value is parked, not released.** A walrus whose statement reads
  its (reference-typed) target anywhere outside the walrus itself lowers to
  `NatPy::rt::natpy_walrus_rebind(x, value)` instead of `(x = value)`. The
  helper (`natpy_rt/object.h`) moves the old handle into a temporary
  `std::optional` that lives until the end of the full-expression and then
  assigns the new value: no extra retain or release, the old object is
  released when the statement's expression ends. Reads inside the walrus's
  own value run before the assignment and do not count, so
  `while (n := n.next) is not None:` and every walrus that is the only
  mention of its name keep the plain assignment, and an ordinary call
  (`a.f(b)`) is emitted exactly as before.
  `test_refcount_analysis_e2e.py` asserts both texts.
- **A copy where parking cannot help.** A Callable local called with an
  argument that rebinds it (`f(len((f := g)(1)))`), a `@value_type`
  receiver (`v.m(v := w)`, whose `this` is the variable's own storage) and a
  receiver rebound by a walrus inside a comprehension argument
  (`cur.m([cur := b for b in bs])`, whose walrus parks the old value only
  inside the comprehension's lowered lambda) are evaluated as a prvalue copy,
  `NatPy::rt::natpy_copy(x)`: C++17 evaluates the callee and the receiver
  before the arguments, so the call runs on what `x` held when it started.
  The check costs nothing for a name no walrus in the function targets.
- **Augmented assignment** reads its target first: `x.n += (x := y).n` stores
  into the object `x` named before the walrus, and `n += (n := 5)` is
  `old + 5`. A bare-name receiver, key or target that the right-hand side
  rebinds is copied into a block-scoped local ahead of the statement (the
  same hoist a side-effecting receiver already gets).
- **A walrus-rebound parameter is never borrowed.** A parameter that is a
  walrus target, or whose value a walrus stores (`(h := p).x`), keeps its
  owning `Ref<T>` (refcount-elision.md Phase 4).
- **Plain assignment needs nothing.** `x.attr = (x := y)` evaluates the value
  first and the target second in both languages (C++17 sequences the right
  operand of `=` first), so the store goes to the new `x`. A subscript
  receiver `xs[i].m(xs := ys)` was already safe: the element read returns an
  owning handle. A `Final` name cannot be a walrus target at all
  (`cannot assign to Final name`).

**Evaluation order.** CPython evaluates left to right: a call's callee (the
receiver of a method), then its positional arguments, then its keyword
arguments as written; an operator's left operand before its right one; a
subscript's object before its key; a slice's bounds in order; and in a store
`obj[key] = value` / `obj.attr = value` the value first, then `obj` and
`key`. C++ leaves the arguments of a function call unsequenced (MSVC
evaluates them right to left, clang left to right) and the operands of `+`,
`<` and the like unsequenced too, and NatPy itself passes keyword arguments
in parameter order. Where the difference is observable the operands are evaluated into locals first, in Python's order,
except the last one that can tell, which then runs after the others wherever it stands
(`src/codegen/evaluation_order.{h,cpp}` decides, from the typed IR; `with_prelude`, emit_source.cpp, writes the locals):

```cpp
// print(f(t("a"), c=t("c"), b=t("b")))   -- f(a, b, c) in parameter order
auto __v0 = t(a);
auto __v1 = t(c);
rt::natpy_print(f(__v0, t(b), __v1));
```

A handle among them is given up where the expression reads it, `f(std::move(__v0), ...)`, when that is once and as a whole
value (refcount-elision.md, Phase 2).

**Statements ahead of an expression.** These locals, a comprehension's loops (§4), and whatever else an expression needs
to have run are a *prelude*, and an expression can hand its own to the expression it is a *leading* operand of: one before
which nothing is evaluated that shows. The statement writes the prelude it is left with before itself. An expression that
is not a leading operand -- evaluated only sometimes, or after something that shows -- keeps its prelude in an immediately
invoked lambda around itself. So does the value of a declaration, an `if` or a `for` whose prelude still holds an object other
than a number or a string: in the enclosing block it would hold memory longer than its use needs;
any other statement gets a block of its own instead.

Each operand is classified as *inert* (a literal, a lambda, `self`, a local
no other operand rebinds, arithmetic on those, a member of a fixed tuple),
*observing* (a read another operand's effects could change: a field, a module
variable, a list's length or element, a local rebound by a walrus) or
*effectful* (a call, a walrus, a property, an operator, comparison, hash or
format that may run user code). An operand may also raise without doing
anything else (`a // b`, `xs[i]`, `math.sqrt(x)`): which one raised first shows
only through the exception, so two operands that can raise only the same one
may run in any order. The reordering applies when two operands are effectful,
when one is effectful and another observes or may raise, or when two may raise
different exceptions. Every hoisted operand is held by value: a
read is copied (so `f(c.n, c.bump())` passes the old `n`, `x + (x := y)`
adds the old `x`), a computed value is initialized in place, and no reference
is ever kept to a member of a temporary (`f().field`), which would dangle. The
one exception is a handle (`Ref<T>`) read out of a field or a module variable:
its local follows the store-effects decision ([store-effects.md](../04-compiler-internals/store-effects.md)
§3) instead of always copying the handle, an owning `auto x = natpy_copy(read)`
when the read is pinned, else the borrowed pointer `auto x = (read).get()`
(also under `-fno-store-effect-pins`), which the lowering dereferences, so the
hoist retains nothing unless something the expression runs may release the
read. A
native value receiver (a `cython.libcpp` container, a primitive) is never copied —
the method must act on the original — so a plain read of one stays in place
and a computed one leaves the call unchanged. Everything else — `f(x, 1)`,
`a + b` on locals, a call with one effectful argument — is emitted in place,
at no cost. A list or set display and an f-string are braced lists, which C++
evaluates in order, and `and`/`or`/ternaries/comparison chains evaluate their
later operands only when they are reached (`a < f() < c` holds `f()`, which
always runs, in a local).
Augmented assignment reads the current `x[k]`/`x.a` before evaluating the
right-hand side when that has effects.

Known deviations (memory-safe, but the value differs from CPython, or a release comes at another moment, which
[memory-model.md §4](../01-type-system/memory-model.md) leaves open):

- *Release timing.* The old object lives until the end of the
  full-expression, not just as long as something evaluated from it (CPython
  frees the rest of an old `h` as soon as `h := g` runs, keeping only
  `h.part`), so a `__del__` under `--no-gc` can run slightly later. A walrus
  inside a comprehension parks the old value only for that element's
  expression, so only a bare receiver is protected (by the copy above).
- *A field or module-variable receiver released by a call* is not a walrus
  case: a field read (`self.part.merge(self.take(b))`, `self.part.detach()`
  replacing `owner.part`) or a module-variable read (`_g.m()` where `m` rebinds
  `_g`) that the rest of its expression may release is read through an owning
  copy, decided by the store-effects pass
  ([store-effects.md](../04-compiler-internals/store-effects.md)), which also
  orders `x[k] = v` and a property store so that `v` runs first.

**`else:` clauses.** A `for`/`while` loop's `else:` runs only when the loop
ends without `break`: every `break` of that loop sets a flag the clause is
guarded by. A `try` statement's `else:` runs only when the body completes
normally, guarded by a flag the body's last statement sets (so it is skipped
after a handler ran and when the body left through
`return`/`break`/`continue`).

### Definite assignment

Every read of a function-local name must be assigned on **every** path that
reaches it, judged after the checker (S5.4,
[pipeline.md](../04-compiler-internals/pipeline.md)); otherwise it is a
compile error. The message is `local variable 'x' referenced before
assignment` when no path assigns it and `local variable 'x' is possibly
unbound` when only some do. It runs over the statement tree of each function
body (and each nested `def`), never module level, and models CPython's
control flow with pyright's precision:

- **Tracked names** are those bound in the function's own scope — assignment,
  annotated assignment *with* a value, augmented assignment, `for` targets,
  imports, `except … as e`, walrus targets, nested `def`/`class` names,
  `del` targets — minus `global`/`nonlocal` names. Parameters are assigned at
  entry. A bare `x: T` binds nothing.
- **Branches** join by intersection. A constant-true `while` has no exit
  edge; an arm the checker decided statically (`dead_branch`,
  `static_tail_unreachable`) is not walked; `return`/`raise`/`break`/
  `continue`, `assert False` and a leading-`return`/`raise` `__emit_cpp__`
  end a path. Unreachable code reports nothing.
- An augmented assignment (`x += 1`) and `del x` read `x` first, so both need it bound, and `del x` leaves it unbound.
- **Loops.** A `for` target is assigned at the top of the body, so the
  header-to-exit edge leaves it possibly unbound after the loop; a
  `while`-body local likewise. `else:` runs only on the no-`break` edge.
- **`try`.** A handler starts from the state at try entry merged with the
  state at every call, `raise`, `assert`, `yield` and `await` in the body
  (an assignment is not a throw point, so `a = f()` has not bound `a` when
  `f` raises). `except … as e` binds `e` for the handler and *unbinds* it
  when the handler ends normally.
- **`finally`** is interpreted once per way of entering it: after normal
  completion, for an in-flight exception, and for each routed
  `return`/`break`/`continue`. Reads inside the block are checked against
  every copy — so a name bound only in the `try` body is *possibly unbound*
  there — while the state after the statement comes from the normal copy
  alone, so names bound on the normal path count as bound.
- **`with`** is `try`/`except` in the desugaring. A handler falls through
  (the exception was swallowed) only when `__exit__` is declared `-> bool`;
  `-> None` cannot swallow, so a name bound in the body is definitely
  assigned afterwards.
- **Walrus** binds definitely only in unconditional position: the first
  operand of `and`/`or`, or a plain statement; the true/false states of
  `and`/`or`/`not` carry the assignments each outcome implies into the
  `if`/`while` branches.
- **Closures.** Creating a nested `def`/lambda/class *reads* the enclosing
  locals it uses (by-value capture, §2), so a closure created before its
  captured local is bound is an error.
- **`NoReturn`.** A call statement of a function declared `-> NoReturn` (or
  `-> Never`, `typing`) ends the path like a `raise`: `sys.exit()`,
  `argparse.ArgumentParser.error()`/`.exit()`, a user `fail(msg)` helper. The
  function is `void` in C++. Its own body may not `return`
  (`'f' is declared NoReturn but returns`) nor reach its end
  (`'f' is declared NoReturn but can reach the end of its body`), and an
  override of a `NoReturn` method must be declared `NoReturn` too (a call
  through the base is taken never to complete). The flag travels in the
  interface, so a `NoReturn` function imported from a library bundle counts
  too.

### Missing return

A function (or nested `def`) whose return type is not `None` may not reach
the end of its body: CPython would return `None` there, which the declared
type does not allow, and its C++ would fall off the end of a non-`void`
function (undefined behavior). The same path analysis decides it, so a
`return`/`raise` on every path, a constant-true `while` without `break`, a
`NoReturn` call, an exhaustive `if`/`elif`/`else` or a `match` whose cases leave no value
([pattern-matching.md §9](pattern-matching.md)) all satisfy it:
`missing return statement: 'f' can reach the end of its body without
returning a value`. A generator (its end is the end of iteration), a `Protocol` member or an
abstract method that is only declared (`...`, `pass`, a docstring), an `@overload` stub and an `@__opaque_body__` body are not
checked, and an `__emit_cpp__` block that returns is trusted to return on the
paths it does not fall through.

## Open design questions

(none remaining in this document)

## See also

- [collections.md](../02-runtime-library/collections.md) — `begin` / `end` and the
  `List<T>` iterator surface.
- [memory-model.md](../01-type-system/memory-model.md) — `object`, `Ref<T>`,
  and the reference-counting model closures rely on for by-value capture.
