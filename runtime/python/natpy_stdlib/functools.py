"""functools -- higher-order functions and callable adapters.

NatPy's `functools` module (scope-triage.md's "itertools / functools /
collections" table). Only the leaf pieces that map cleanly onto NatPy's
static, monomorphized-template call model are implemented here:

- `reduce` -- a single left-fold loop over `Iterable[T]`, generic in `T`
  exactly like `min`/`max`/`sum` in `builtins.py`. No dynamic dispatch
  involved.
- `partial` -- a call `partial(f, a, b, kw=c)` is a compiler-recognized construct, not this module's
  function: it lowers at the call site to a lambda over the remaining positional parameters of `f`, with
  the bound values evaluated once (functions-and-calls.md §12), and has type `Callable[[remaining...], R]`.
  The `Partial` class and the generic `partial` function declared below cover one shape -- binding the
  leading argument of a two-argument `Callable`-typed variable -- and are what
  `partial(callable_variable, x)` with exactly that shape returns.

`lru_cache` and `cache` are compiler-recognized decorators (memoizing a function or an instance method of a
non-generic reference class per argument tuple), declared below only so the imports resolve. `total_ordering`,
`singledispatch`, `cached_property` and `partialmethod` are explicitly OUT OF SCOPE (decorator/descriptor/MRO-
dependent; see modules.md/scope-triage.md) and are not implemented here. `wraps` is a compile-time marker
(function-decorators.md §10), declared below only so `from functools import wraps` resolves.

Usage note for `reduce` (tests in `tests/cases/functools_wave1.py`; `partial` is covered by
`tests/cases/functools_partial_general.py` and, for the `Partial` form, `functools_partial_native.py`):
`reduce`'s `function` parameter is a generic type param that appears only inside a `Callable[...]`
annotation -- a non-deduced context for a bare top-level function passed directly at the call site (a raw
C++ function pointer needs a user-defined conversion to `std::function` that template argument deduction
never considers). Bind the function to a `Callable[...]`-typed variable first, the same pattern
`sorted`/`map`/`filter` call sites already use for a `key=`/predicate argument (see
`tests/cases/builtins_sequence.py`):

    add_fn: Callable[[int, int], int] = add
    total = reduce(add_fn, [1, 2, 3])

An unannotated local declared from a generic function's call (`reduce`'s `initial=` argument as a bare
literal) does not reliably work today: NatPy's own type inference for it does not substitute the function's
type parameters with their call-site-deduced types, so bind the literal to a concretely `T | None`-typed
variable first. This is a narrow gap in generic-call type inference, not a `functools` restriction.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, Iterator

from natpy import value_type


def reduce[T](function: Callable[[T, T], T], iterable: Iterable[T], initial: T | None = None) -> T:
    it: Iterator[T] = iterable.__iter__()
    accumulator: T

    # Written as two guard-clause branches (each ending in its own `return`)
    # rather than a single `if initial is None: ... else: accumulator =
    # initial` -- control-flow.md/nullability.md's control-flow narrowing
    # only resolves an `else` branch's type when the `if` branch is proven
    # to always exit (a guard clause); an `if` branch that merely falls
    # through to shared code after the `is None` check (as the single-
    # branch form would) leaves `initial` in the `else` branch un-narrowed,
    # which does not type-check against a bare `T`. Two exiting branches
    # sidesteps that limitation entirely, at the cost of the loop appearing
    # twice.
    if initial is None:
        if not it.__next__():
            raise TypeError("reduce() of empty iterable with no initial value")
        accumulator = it.__value__()
        while True:
            if not it.__next__():
                break
            accumulator = function(accumulator, it.__value__())
        return accumulator

    accumulator = initial
    while True:
        if not it.__next__():
            break
        accumulator = function(accumulator, it.__value__())
    return accumulator


class Partial[A, B, R]:
    """A callable binding the leading positional argument of a two-argument
    callable. `Partial(f, a)(b)` is equivalent to `f(a, b)`.

    This is the one arity/shape `functools.partial` reduces to that fits
    NatPy's static call model without variadic-generic machinery -- see this
    module's docstring.
    """
    _func: Callable[[A, B], R]
    _bound: A

    def __init__(self, func: Callable[[A, B], R], bound: A) -> None:
        self._func = func
        self._bound = bound

    def __call__(self, b: B) -> R:
        return self._func(self._bound, b)


def partial[A, B, R](func: Callable[[A, B], R], a: A) -> Partial[A, B, R]:
    return Partial(func, a)


class wraps:
    """`@wraps(func)` on a decorator's innermost wrapper (function-decorators.md §10): a
    compiler-recognized marker, never instantiated -- declared only so `from functools import
    wraps` resolves, like `typing`'s compile-time markers."""


@value_type
@dataclass(frozen=True)
class _CacheInfo:
    """What `f.cache_info()` of an `@lru_cache` function gives; `maxsize` is None for an unbounded cache."""
    hits: int
    misses: int
    maxsize: int | None
    currsize: int

    def __repr__(self) -> str:
        return f"CacheInfo(hits={self.hits}, misses={self.misses}, maxsize={self.maxsize}, currsize={self.currsize})"


class lru_cache:
    """`@lru_cache` / `@lru_cache(maxsize=N)` on a function or an instance method of a non-generic reference class:
    a compiler-recognized decorator that memoizes the result per argument tuple (positional-or-keyword parameters
    only), keeping the `maxsize` most recently used (`None`: unbounded). Declared only so `from functools import
    lru_cache` resolves; never instantiated."""


class cache:
    """`@cache` -- `@lru_cache(maxsize=None)`; a compiler-recognized marker like `lru_cache`."""

