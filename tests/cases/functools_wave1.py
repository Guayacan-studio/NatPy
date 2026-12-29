# natpy-test: kind=case expect=run
# summary: functools.reduce (left fold, initial-value handling, empty-iterable
#   TypeError)
# exercises: runtime/python/natpy_stdlib/functools.py, 05-stdlib/scope-triage.md
#   itertools/functools/collections table
#
# functools.partial/Partial are covered separately, in
# functools_partial_native.py (kind=native-only): `Partial` isn't a name
# CPython's own `functools` has, so any fixture that names it directly can't
# be a `kind=case` differential fixture against the CPython oracle -- see
# that file's header comment for the full reasoning.

from __future__ import annotations
from typing import Callable
from functools import reduce
from test_registry import ITestRegistry


def add(a: int, b: int) -> int:
    return a + b


def mul(a: int, b: int) -> int:
    return a * b


# `reduce` is generic in the callable's argument/return type, and that type
# param only appears inside the `Callable[[T, T], T]` parameter -- a
# non-deduced context for a bare top-level function (a raw C++ function
# pointer needs a user-defined conversion to `std::function`, which template
# argument deduction never considers). Binding the function to a
# `Callable[...]`-typed variable first (same pattern `sorted`/`map`/`filter`
# call sites already use for a `key=`/predicate argument, see
# builtins_sequence.py) makes the conversion happen before the call, so
# deduction sees a concrete `std::function` and succeeds.
add_fn: Callable[[int, int], int] = add
mul_fn: Callable[[int, int], int] = mul


# ---- reduce_sum ----

def test_reduce_sum() -> None:
    nums: list[int] = [1, 2, 3, 4, 5]
    total: int = reduce(add_fn, nums)
    assert total == 15


# ---- reduce_with_initial ----

def test_reduce_with_initial() -> None:
    # The `initial` argument is bound to a concretely `int | None`-typed
    # variable first, same reasoning as `add_fn`/`mul_fn` above: a *bare*
    # literal passed directly for `reduce`'s `initial: T | None` parameter
    # cannot be deduced against the callee's `std::optional<T>` C++
    # parameter type (deduction requires the argument to already look like
    # `optional<...>`, and only after deduction succeeds does the ordinary
    # implicit `T -> std::optional<T>` conversion get a chance to apply).
    # Declaring `ten: int | None = 10` first forces that conversion to
    # happen up front, at a concrete (non-generic) type, so the value
    # `reduce` actually receives is already `std::optional<int64_t>`.
    nums: list[int] = [1, 2, 3, 4]
    ten: int | None = 10
    product: int = reduce(mul_fn, nums, ten)
    assert product == 240


# ---- reduce_empty_with_initial ----

def test_reduce_empty_with_initial() -> None:
    empty: list[int] = []
    forty_two: int | None = 42
    result: int = reduce(add_fn, empty, forty_two)
    assert result == 42


# ---- reduce_empty_no_initial ----

def test_reduce_empty_no_initial() -> None:
    empty: list[int] = []
    raised: bool = False
    try:
        reduce(add_fn, empty)
    except TypeError:
        raised = True
    assert raised


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_reduce_sum, test_reduce_sum.__name__)
    registry.add_test_method(test_reduce_with_initial, test_reduce_with_initial.__name__)
    registry.add_test_method(test_reduce_empty_with_initial, test_reduce_empty_with_initial.__name__)
    registry.add_test_method(test_reduce_empty_no_initial, test_reduce_empty_no_initial.__name__)
