# natpy-test: kind=case expect=run
# summary: the natpy shim's likely()/unlikely() branch hints -- the identity on a bool under CPython; the whole test of an
#   if/elif becomes a C++20 [[likely]]/[[unlikely]] branch, anywhere else a __builtin_expect hint; a hinted None test still
#   narrows -- and @__inline__ on overloaded and union-parameter functions; plus the stdlib math wrappers that are now
#   @__inline__ with unlikely() domain guards, which still raise CPython's ValueError/OverflowError (math.sqrt(-1), log,
#   log2, log10, asin, acos, pow, fmod, floor/trunc of NaN/inf)
# exercises: 04-compiler-internals/cpp-glue.md

from __future__ import annotations

import math
from typing import Callable, overload

from natpy import __inline__, likely, unlikely
from test_registry import ITestRegistry


class BhNode:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


@__inline__
def bh_root(x: int | float) -> float:
    if unlikely(x < 0):
        raise ValueError("negative")
    return float(x) ** 0.5


@overload
def bh_twice(x: int) -> int: ...
@overload
def bh_twice(x: float) -> float: ...
@__inline__
def bh_twice(x: int | float) -> int | float:
    if likely(x != 0):
        return x * 2
    return x


class BhScale:
    k: int

    def __init__(self, k: int) -> None:
        self.k = k

    @__inline__
    def apply(self, x: int | float) -> float:
        if unlikely(self.k == 0):
            raise ZeroDivisionError("zero scale")
        return x * self.k


def bh_value_of(n: BhNode | None) -> int:
    if unlikely(n is None):
        return -1
    return n.v


def bh_classify(i: int) -> str:
    if unlikely(i < 0):
        return "negative"
    elif likely(i < 10):
        return "small"
    else:
        return "large"


def bh_outcome(f: Callable[[], float]) -> int:
    try:
        f()
    except ValueError:
        return 1
    except OverflowError:
        return 2
    return 0


def bh_int_outcome(f: Callable[[], int]) -> int:
    try:
        f()
    except ValueError:
        return 1
    except OverflowError:
        return 2
    return 0


def test_branch_hints_values() -> None:
    assert unlikely(3 > 2) is True
    assert likely(False) is False
    flag: bool = unlikely(1 == 1)
    assert flag
    assert str(likely(True)) == "True"
    count = 0
    while likely(count < 5):
        count += 1
    assert count == 5
    assert bh_classify(-3) == "negative"
    assert bh_classify(4) == "small"
    assert bh_classify(40) == "large"
    assert bh_value_of(None) == -1
    assert bh_value_of(BhNode(7)) == 7
    both = likely(count == 5) and not unlikely(count == 0)
    assert both


def test_branch_hints_inline_overloads() -> None:
    assert bh_root(4) == 2.0
    assert bh_root(2.25) == 1.5
    try:
        bh_root(-1)
        assert False
    except ValueError as e:
        assert str(e) == "negative"
    assert bh_twice(3) == 6
    assert bh_twice(1.5) == 3.0
    assert bh_twice(0) == 0
    s = BhScale(3)
    assert s.apply(2) == 6
    assert s.apply(0.5) == 1.5
    try:
        BhScale(0).apply(1)
        assert False
    except ZeroDivisionError as e:
        assert str(e) == "zero scale"


def test_branch_hints_math_domain_errors() -> None:
    # The exception class only; tests/cases/math_error_messages.py pins the texts.
    assert math.sqrt(16) == 4.0
    assert math.sqrt(2.25) == 1.5
    assert bh_outcome(lambda: math.sqrt(-1)) == 1
    assert bh_outcome(lambda: math.sqrt(-1.0)) == 1
    assert bh_outcome(lambda: math.sqrt(-1e-300)) == 1
    assert bh_outcome(lambda: math.log(0.0)) == 1
    assert bh_outcome(lambda: math.log(-2.0, 10.0)) == 1
    assert bh_outcome(lambda: math.log2(0.0)) == 1
    assert bh_outcome(lambda: math.log2(-2.0)) == 1
    assert bh_outcome(lambda: math.log10(0.0)) == 1
    assert bh_outcome(lambda: math.log10(-2.0)) == 1
    assert math.log2(8.0) == 3.0
    assert math.log10(1000.0) == 3.0
    assert bh_outcome(lambda: math.asin(1.5)) == 1
    assert bh_outcome(lambda: math.acos(-2.0)) == 1
    assert math.acos(1.0) == 0.0
    assert bh_outcome(lambda: math.pow(0.0, -1.0)) == 1
    assert bh_outcome(lambda: math.pow(-8.0, 1.0 / 3.0)) == 1
    assert bh_outcome(lambda: math.pow(10.0, 400.0)) == 2
    assert math.pow(2.0, 10.0) == 1024.0
    assert bh_outcome(lambda: math.fmod(math.inf, 1.0)) == 1
    assert bh_outcome(lambda: math.exp(1000.0)) == 2
    assert bh_outcome(lambda: math.sin(math.inf)) == 1
    assert bh_int_outcome(lambda: math.floor(math.nan)) == 1
    assert bh_int_outcome(lambda: math.trunc(math.inf)) == 2
    assert math.floor(-2.5) == -3
    assert math.ceil(2.1) == 3
    assert math.isnan(math.nan) and math.isinf(math.inf) and math.isfinite(1.0)
    assert math.hypot(3.0, 4.0) == 5.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_branch_hints_values, test_branch_hints_values.__name__)
    registry.add_test_method(test_branch_hints_inline_overloads, test_branch_hints_inline_overloads.__name__)
    registry.add_test_method(test_branch_hints_math_domain_errors, test_branch_hints_math_domain_errors.__name__)
