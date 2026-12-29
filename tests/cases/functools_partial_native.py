# natpy-test: kind=native-only expect=run
# summary: functools.partial/Partial -- binding the leading positional
#   argument of a two-argument callable, exercised with a real
#   `Partial[int, int, int]`-typed local (stored, then called multiple
#   times with different remaining arguments). native-only rather than a
#   `kind=case` differential fixture: `Partial` is a NatPy-only addition to
#   `functools` (CPython's real `functools` has no such class), so a
#   fixture that names it directly can't import cleanly under the CPython
#   oracle the way a `kind=case` fixture must (see functools.py's own
#   module docstring for why `partial` is scoped to exactly this shape).
# exercises: runtime/python/natpy_stdlib/functools.py, 05-stdlib/scope-triage.md
#   itertools/functools/collections table, functions-and-calls.md §7
#   (__call__ lowering to operator())

from __future__ import annotations
from typing import Callable
from functools import partial, Partial


def add(a: int, b: int) -> int:
    return a + b


def mul(a: int, b: int) -> int:
    return a * b


# Bound to `Callable[...]`-typed variables first for the same reason
# functools_wave1.py's `reduce` call sites do -- `partial`'s `func` type
# param only appears inside `Callable[[A, B], R]`, a non-deduced context for
# a bare top-level function.
add_fn: Callable[[int, int], int] = add
mul_fn: Callable[[int, int], int] = mul


def test_partial_binds_leading_arg() -> None:
    # The result is stored in an explicitly `Partial[int, int, int]`-typed
    # local rather than left unannotated: NatPy's own type inference for an
    # *unannotated* local declared from a generic function's call does not
    # substitute that function's own type parameters with their call-site-
    # deduced concrete types (it would render the still-generic parameter
    # names verbatim into the emitted C++ declaration) -- an explicit
    # annotation sidesteps that gap entirely, the same "Construction with
    # explicit instantiation" spelling generics.md documents for any other
    # generic class.
    add5: Partial[int, int, int] = partial(add_fn, 5)
    assert add5(10) == 15
    assert add5(0) == 5
    # Called multiple times with different remaining arguments, proving the
    # bound leading argument (5) stays fixed across calls.
    assert add5(100) == 105

    times3: Partial[int, int, int] = partial(mul_fn, 3)
    assert times3(4) == 12
    assert times3(7) == 21
    assert times3(0) == 0

    # Two independently-bound instances of the same underlying function
    # don't share state.
    add5_again: Partial[int, int, int] = partial(add_fn, 5)
    add10: Partial[int, int, int] = partial(add_fn, 10)
    assert add5_again(1) == 6
    assert add10(1) == 11


def __main__() -> int:
    test_partial_binds_leading_arg()
    return 0
