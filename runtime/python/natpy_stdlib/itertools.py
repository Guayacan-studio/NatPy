"""itertools -- iterator building blocks (finite + infinite generator tier).

Scope: `chain`, `islice`, `groupby` (finite tier) plus `count`, `cycle`,
`repeat` (infinite-generator tier, which needs `yield`/generator lowering --
docs/03-semantics/control-flow.md §3), and the combinatoric and filtering
iterators `product`, `permutations`, `combinations`,
`combinations_with_replacement`, `accumulate`, `starmap`, `takewhile`,
`dropwhile`, `filterfalse`, `compress`, `pairwise`, `batched`, `zip_longest`
and `chain_from_iterable` (defined at the end of the module). They yield
CPython's results in CPython's order; their NatPy-specific shapes are:
elements have the one static type `T`, a tuple of a variable number of
elements is `tuple[T, ...]`; `chain.from_iterable` is the function
`chain_from_iterable`; `accumulate` needs its function
(`accumulate(xs, lambda a, b: a + b)`: the default addition would need `+` on
an unconstrained type) and `starmap` takes pairs; `zip_longest` needs its
`fillvalue` (a `None` default has no place in a `tuple[T, ...]`). Not
provided: `tee`.
Every function here is an ordinary generator (`def ...: yield ...`),
compiled to the C++20 coroutine lowering (`GeneratorImpl<T>`) like any other
NatPy generator -- no new compiler/runtime primitives were needed.

`chain(*iterables)` matches CPython. The remaining signatures below are
**deliberate, documented deviations** from CPython's `itertools` where
NatPy's static/generic model can't express the CPython shape 1:1. See each
function's own docstring for the detail:

- **No `chain.from_iterable`.** CPython's `chain` is a generic *class*;
  NatPy's is a generic function (a generic class's constructor call can't
  infer its type arguments from its own arguments yet), so there is no
  class to hang the alternate constructor on. `chain(*iterables)` covers a
  sequence of iterables that is already in hand.
- **No `@overload`-based arity dispatch.** `typing.overload` is a true no-op
  in NatPy (registration-time skip, no multi-arity binding) -- see
  docs/05-stdlib/modules.md's `typing` row. `islice` reimplements CPython's
  own 2/3/4-positional-argument dispatch **by hand**, with plain defaulted
  parameters, rather than `@overload` -- observably identical to CPython for
  ordinary positional calls (see `islice`'s own docstring for the one corner
  it can't reach: a literal `None` stop).
- **No lazy sub-iterators, and no lazy lists at all.** `groupby` is an
  **entirely eager**, non-generator function returning a concrete
  `list[tuple[K, list[T]]]`, always consumed through an explicitly,
  concretely re-annotated local at the call site (`groups:
  list[tuple[str, list[str]]] = groupby(...)`). This works around a general
  gap: a call to *any* generic free function (`def f[T](...)`, not just a
  generator) whose result is stored in an unannotated local, or driven by a
  `for` loop, gets typed from that function's own *declaration-time*
  return/element type -- which still carries the bare, unsubstituted type
  parameter names (`K`/`T`) baked in, not the concrete types this call
  site's own arguments determined. NatPy's codegen then either emits those
  bare names as undeclared C++ identifiers (`sorted()` itself, one of the
  most basic generic stdlib functions, miscompiles the same way for
  `x = sorted(xs)`), or -- specifically when the generic element type is
  itself a `tuple[...]` (`groupby`'s shape) -- gets misidentified by the
  `for`-loop lowering as "iterating a literal tuple value's own slots"
  (control-flow.md's separate, unrelated tuple-iteration rule) instead of
  "driving a generator that repeatedly yields tuples" (reproducible even
  with a wholly non-generic generator yielding `tuple[str, list[int]]` and
  consumed by a `for` loop). Both are general compiler gaps outside this
  module's scope to fix. The explicit
  annotation on `groups` provides the local's storage type directly,
  bypassing the broken declaration-time-type lookup entirely, and a
  concrete `list[...]`'s own `for`-loop lowering is the ordinary container
  fast path, not the generator/tuple-owns-slots paths above. See
  `tests/cases/itertools_wave1.py` for the required call-site shape.

`count`, `cycle`, and `repeat` need **no signature deviation**: none of them
return a *generic* type whose generator element is itself a `tuple`, and
every call in this module's own test fixture drives them directly with a
`for` loop (never stores the raw call result in a local first), so neither
of the two gaps above is triggered. They match CPython's own signatures and
semantics 1:1.
"""
from __future__ import annotations

from typing import Callable, Iterable, Iterator


# --- chain ---------------------------------------------------------------


def chain[T](*iterables: Iterable[T]) -> Iterator[T]:
    """Yield elements from each iterable in *iterables*, in order. `T` is the
    iterables' common element type: `chain(nodes, bases)` yields `Base`."""
    for iterable in iterables:
        for x in iterable:
            yield x


# --- islice ----------------------------------------------------------------


def _islice_bounds(p1: int, p2: int | None, p3: int | None) -> tuple[int, int, int]:
    """Resolve `islice`'s argc-based dispatch into `(start, stop, step)`.

    Two sequential guard clauses (each a plain `if <name> is None: return
    ...`, control-flow.md's own recognized narrowing idiom) rather than an
    `if`/`elif`/`else` chain (nullability.md §4 notes narrowing does not
    cross `elif`/`else` chains) -- this shape lets each guard's own
    narrowed `p2`/`p3` value carry forward to the statements below it.
    """
    if p2 is None:
        return 0, p1, 1
    if p3 is None:
        return p1, p2, 1
    return p1, p2, p3


def islice[T](iterable: Iterable[T], p1: int, p2: int | None = None, p3: int | None = None) -> Iterator[T]:
    """Yield a slice of *iterable*, CPython's own 2/3/4-positional-argument
    `islice(iterable, stop)` / `islice(iterable, start, stop)` /
    `islice(iterable, start, stop, step)` argument-count dispatch --
    NatPy's `@overload` has no multi-arity dispatch (see module docstring),
    so this reimplements the *same* argc-based dispatch
    CPython's own C-level `islice` type performs, by hand, over 3 plain
    (positionally-named `p1`/`p2`/`p3`, since which of `start`/`stop`/`step`
    `p2 `is depends on how many were actually passed) defaulted parameters:
    - 2 positional args (`p2`/`p3` both omitted): `p1` is `stop`, `start=0`,
      `step=1` -- CPython's `islice(iterable, stop)`.
    - 3 positional args (`p3` omitted): `p1`/`p2` are `start`/`stop`,
      `step=1` -- CPython's `islice(iterable, start, stop)`.
    - 4 positional args: `p1`/`p2`/`p3` are `start`/`stop`/`step` --
      CPython's `islice(iterable, start, stop, step)`.
    Calling with these positional shapes is observably identical to
    CPython's own `islice`; the only loss is CPython's `stop=None` spelling
    for "no upper bound" (not reachable through this dispatch, since a
    `None` `p1`/`p2` can't be told apart from "omitted") and keyword calls
    (CPython's own `islice` doesn't accept keywords either, so this isn't a
    new restriction). *step* must be a positive integer (CPython's own
    restriction).
    """
    start, stop, step = _islice_bounds(p1, p2, p3)

    it: Iterator[T] = iterable.__iter__()
    i: int = 0
    while it.__next__():
        val: T = it.__value__()
        if i >= stop:
            break
        if i >= start and (i - start) % step == 0:
            yield val
        i += 1


# --- groupby ---------------------------------------------------------------


def groupby[T, K](iterable: Iterable[T], key: Callable[[T], K]) -> list[tuple[K, list[T]]]:
    """Return `(key, group)` pairs for each consecutive run of equal keys.

    Two stacked deviations from CPython, both explained in full in the
    module docstring:

    1. Each `group` is a materialized `list[T]`, not CPython's lazy
       sub-iterator sharing mutable state with the outer iterator (unsound
       under NatPy's static generator model).
    2. The whole result is an eagerly-built `list[tuple[K, list[T]]]`, not
       a lazily-`yield`-ed `Iterator[...]` -- forced by a confirmed,
       general NatPy codegen gap around generic free functions (see module
       docstring), not a design preference. Callers must bind the result
       through an **explicitly, concretely re-annotated local**
       (`groups: list[tuple[str, list[str]]] = groupby(...)`) -- this
       sidesteps the gap; storing into a bare/unannotated name miscompiles.

    Like CPython, this only groups *consecutive* equal keys -- non-adjacent
    runs of an equal key value are separate entries, not merged. Key
    equality is plain `==`.

    A third, C++-level (not NatPy-specific) constraint on *key*: it must be
    a *nested* function/lambda value (compiles to `std::function`), not a
    bare reference to a module-level `def` (compiles to a raw C++ function
    pointer) -- `key`'s parameter type is `std::function<K(T)>`, and C++
    template argument deduction cannot deduce `K` through the implicit,
    non-deduced conversion from a function pointer to `std::function`. A
    `std::function`-typed argument (what a nested def or lambda already is)
    deduces fine. See `tests/cases/itertools_wave1.py`'s own `first_letter`
    for the working shape.
    """
    it: Iterator[T] = iterable.__iter__()
    result: list[tuple[K, list[T]]] = list[tuple[K, list[T]]]()
    has_current: bool = it.__next__()
    if has_current:
        current_key: K = key(it.__value__())
        current_group: list[T] = list[T]()
        current_group.append(it.__value__())
        while it.__next__():
            val: T = it.__value__()
            k: K = key(val)
            if k == current_key:
                current_group.append(val)
            else:
                result.append((current_key, current_group))
                current_key = k
                current_group = list[T]()
                current_group.append(val)
        result.append((current_key, current_group))
    return result


# --- count / cycle / repeat (infinite generators) --------------------------


def count(start: int = 0, step: int = 1) -> Iterator[int]:
    """Count up (or down, for negative *step*) from *start* forever.

    Infinite generator -- callers must bound consumption themselves (e.g.
    `islice(count(), n)` or a manual counting `break`); an unbounded
    `for x in count():` never terminates.
    """
    n: int = start
    while True:
        yield n
        n += step


def cycle[T](iterable: Iterable[T]) -> Iterator[T]:
    """Repeat the elements of *iterable* forever.

    *iterable* may be single-pass, so this buffers every element into an
    internal `list[T]` the first time through, then repeats that buffer
    forever (matching CPython's own `cycle` buffering behavior). If
    *iterable* is empty, `cycle` yields nothing and returns, exactly like
    CPython. Infinite generator when non-empty -- callers must bound
    consumption themselves.
    """
    buf: list[T] = list()
    for x in iterable:
        buf.append(x)
        yield x
    while len(buf) > 0:
        for x in buf:
            yield x


def repeat[T](x: T, times: int | None = None) -> Iterator[T]:
    """Yield *x* repeatedly: forever if *times* is `None`, else *times* times.

    Infinite generator when `times is None` -- callers must bound
    consumption themselves.
    """
    if times is None:
        while True:
            yield x
    else:
        i: int = 0
        while i < times:
            yield x
            i += 1


# --- the combinatoric and filtering iterators -------------------------------------
# Added after the first tier. Same conventions as above: ordinary generators, homogeneous element type `T`
# (a tuple of a variable number of elements is `tuple[T, ...]`), CPython's order of results.


def chain_from_iterable[T](iterables: Iterable[Iterable[T]]) -> Iterator[T]:
    """`chain.from_iterable`: yield the elements of each iterable of *iterables* in turn."""
    for iterable in iterables:
        for x in iterable:
            yield x


def product[T](*iterables: Iterable[T], repeat: int = 1) -> Iterator[tuple[T, ...]]:
    """Cartesian product of the input iterables, as tuples, the rightmost varying fastest (CPython's order);
    ``repeat`` repeats the whole sequence of iterables. No input iterables gives one empty tuple."""
    if repeat < 0:
        raise ValueError("repeat argument cannot be negative")
    pools: list[list[T]] = []
    for iterable in iterables:
        pool: list[T] = []
        for x in iterable:
            pool.append(x)
        pools.append(pool)
    all_pools: list[list[T]] = []
    r: int = 0
    while r < repeat:
        for pool2 in pools:
            all_pools.append(pool2)
        r += 1
    n: int = len(all_pools)
    for pool3 in all_pools:
        if len(pool3) == 0:
            return
    indices: list[int] = []
    k: int = 0
    while k < n:
        indices.append(0)
        k += 1
    while True:
        row: list[T] = []
        j: int = 0
        while j < n:
            row.append(all_pools[j][indices[j]])
            j += 1
        yield tuple(row)
        i: int = n - 1
        while i >= 0:
            indices[i] += 1
            if indices[i] < len(all_pools[i]):
                break
            indices[i] = 0
            i -= 1
        if i < 0:
            return


def permutations[T](iterable: Iterable[T], r: int | None = None) -> Iterator[tuple[T, ...]]:
    """Successive *r*-length permutations of the elements (all of them when *r* is omitted), in lexicographic
    order of positions, as CPython's."""
    pool: list[T] = []
    for x in iterable:
        pool.append(x)
    n: int = len(pool)
    size: int = n if r is None else r
    if size < 0:
        raise ValueError("r must be non-negative")
    if size > n:
        return
    indices: list[int] = []
    cycles: list[int] = []
    k: int = 0
    while k < n:
        indices.append(k)
        k += 1
    c: int = n
    while c > n - size:
        cycles.append(c)
        c -= 1
    first: list[T] = []
    for idx in indices[:size]:
        first.append(pool[idx])
    yield tuple(first)
    while n > 0:
        i: int = size - 1
        done: bool = True
        while i >= 0:
            cycles[i] -= 1
            if cycles[i] == 0:
                moved: int = indices[i]
                del indices[i]
                indices.append(moved)
                cycles[i] = n - i
            else:
                j: int = cycles[i]
                tmp: int = indices[i]
                indices[i] = indices[n - j]
                indices[n - j] = tmp
                row: list[T] = []
                for idx2 in indices[:size]:
                    row.append(pool[idx2])
                yield tuple(row)
                done = False
                break
            i -= 1
        if done:
            return


def combinations[T](iterable: Iterable[T], r: int) -> Iterator[tuple[T, ...]]:
    """Successive *r*-length combinations of the elements, in lexicographic order of positions."""
    if r < 0:
        raise ValueError("r must be non-negative")
    pool: list[T] = []
    for x in iterable:
        pool.append(x)
    n: int = len(pool)
    if r > n:
        return
    indices: list[int] = []
    k: int = 0
    while k < r:
        indices.append(k)
        k += 1
    first: list[T] = []
    for idx in indices:
        first.append(pool[idx])
    yield tuple(first)
    while True:
        i: int = r - 1
        while i >= 0 and indices[i] == i + n - r:
            i -= 1
        if i < 0:
            return
        indices[i] += 1
        j: int = i + 1
        while j < r:
            indices[j] = indices[j - 1] + 1
            j += 1
        row: list[T] = []
        for idx2 in indices:
            row.append(pool[idx2])
        yield tuple(row)


def combinations_with_replacement[T](iterable: Iterable[T], r: int) -> Iterator[tuple[T, ...]]:
    """Successive *r*-length combinations of the elements with repeats allowed, in lexicographic order of positions."""
    if r < 0:
        raise ValueError("r must be non-negative")
    pool: list[T] = []
    for x in iterable:
        pool.append(x)
    n: int = len(pool)
    if n == 0 and r > 0:
        return
    indices: list[int] = []
    k: int = 0
    while k < r:
        indices.append(0)
        k += 1
    first: list[T] = []
    for idx in indices:
        first.append(pool[idx])
    yield tuple(first)
    while True:
        i: int = r - 1
        while i >= 0 and indices[i] == n - 1:
            i -= 1
        if i < 0:
            return
        value: int = indices[i] + 1
        j: int = i
        while j < r:
            indices[j] = value
            j += 1
        row: list[T] = []
        for idx2 in indices:
            row.append(pool[idx2])
        yield tuple(row)


def accumulate[T](iterable: Iterable[T], func: Callable[[T, T], T], initial: T | None = None) -> Iterator[T]:
    """Running results of the binary *func* over *iterable* (``func(func(a, b), c)``, ...); with *initial* the
    sequence starts with it. *func* is required here: the default addition of CPython's version needs ``+`` on an
    unconstrained type, so spell it ``lambda a, b: a + b``."""
    it: Iterator[T] = iterable.__iter__()
    total: T
    if initial is not None:
        total = initial
    else:
        if not it.__next__():
            return
        total = it.__value__()
    yield total
    while it.__next__():
        total = func(total, it.__value__())
        yield total


def starmap[A, B, R](function: Callable[[A, B], R], iterable: Iterable[tuple[A, B]]) -> Iterator[R]:
    """Apply a two-argument *function* to each pair of *iterable* (the arity NatPy's static typing can express)."""
    for pair in iterable:
        yield function(pair[0], pair[1])


def takewhile[T](predicate: Callable[[T], bool], iterable: Iterable[T]) -> Iterator[T]:
    """Yield elements while *predicate* is true, then stop."""
    for x in iterable:
        if predicate(x):
            yield x
        else:
            return


def dropwhile[T](predicate: Callable[[T], bool], iterable: Iterable[T]) -> Iterator[T]:
    """Skip elements while *predicate* is true, then yield the rest."""
    dropping: bool = True
    for x in iterable:
        if dropping and predicate(x):
            continue
        dropping = False
        yield x


def filterfalse[T](predicate: Callable[[T], bool] | None, iterable: Iterable[T]) -> Iterator[T]:
    """Yield the elements for which *predicate* is false (with `None`, the falsy elements are not kept: use
    ``predicate=lambda x: bool(x)`` -- a truthiness test needs a static type)."""
    for x in iterable:
        if predicate is None:
            yield x
        elif not predicate(x):
            yield x


def compress[T](data: Iterable[T], selectors: Iterable[bool]) -> Iterator[T]:
    """Yield the elements of *data* whose matching *selectors* entry is true; stops with the shorter input."""
    sel: Iterator[bool] = selectors.__iter__()
    for x in data:
        if not sel.__next__():
            return
        if sel.__value__():
            yield x


def pairwise[T](iterable: Iterable[T]) -> Iterator[tuple[T, T]]:
    """Successive overlapping pairs: ``pairwise('ABCD')`` gives ``AB BC CD``."""
    it: Iterator[T] = iterable.__iter__()
    if not it.__next__():
        return
    previous: T = it.__value__()
    while it.__next__():
        current: T = it.__value__()
        yield (previous, current)
        previous = current


def batched[T](iterable: Iterable[T], n: int, strict: bool = False) -> Iterator[tuple[T, ...]]:
    """Batches of up to *n* elements as tuples; the last may be shorter (``ValueError`` if *strict*)."""
    if n < 1:
        raise ValueError("n must be at least one")
    batch: list[T] = []
    for x in iterable:
        batch.append(x)
        if len(batch) == n:
            yield tuple(batch)
            batch = []
    if len(batch) > 0:
        if strict:
            raise ValueError("batched(): incomplete batch")
        yield tuple(batch)


def zip_longest[T](*iterables: Iterable[T], fillvalue: T) -> Iterator[tuple[T, ...]]:
    """Zip the iterables, padding the shorter ones with *fillvalue* until the longest ends. *fillvalue* is
    required and has the elements' type: CPython's default `None` has no place in a `tuple[T, ...]`."""
    iterators: list[Iterator[T]] = []
    finished: list[bool] = []
    for iterable in iterables:
        iterators.append(iterable.__iter__())
        finished.append(False)
    if len(iterators) == 0:
        return
    while True:
        row: list[T] = []
        i: int = 0
        any_value: bool = False
        while i < len(iterators):
            value: T = fillvalue
            if not finished[i]:
                if iterators[i].__next__():
                    value = iterators[i].__value__()
                    any_value = True
                else:
                    finished[i] = True
            row.append(value)
            i += 1
        if not any_value:
            return
        yield tuple(row)
