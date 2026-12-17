# natpy-test: kind=case expect=run
# summary: a builtin's name rebound in the module or in a function is what CPython calls -- a module-level `def len`
#   and `def abs`, a `Callable` parameter named `len`, a nested `def abs` -- never the builtin of the same spelling:
#   not in the checker, not in the emitted call, and not in the loop analyses that trust `len(L)` to measure `L`
#   (a frozen region whose bound is the module's own `len` keeps its bounds check and raises IndexError).
# exercises: 05-stdlib/builtins.md, 03-semantics/functions-and-calls.md, 04-compiler-internals/refcount-elision.md

from __future__ import annotations

from typing import Callable

from test_registry import ITestRegistry


def len(xs: list[int]) -> int:
    return 5


def abs(x: int) -> int:
    return 100


def _mylen(xs: list[int]) -> int:
    return 42


def via_parameter(len: Callable[[list[int]], int]) -> int:
    return len([1, 2])


def via_nested_def() -> int:
    def abs(x: int) -> int:
        return 7

    return abs(-3)


def region_bound_by_own_len(xs: list[int]) -> int:
    s = 0
    try:
        for i in range(len(xs)):
            s += xs[i]
    except IndexError:
        s += 1000
    return s


def frozen_list_measured_by_own_len() -> int:
    xs = [1, 2, 3]
    n = len(xs)
    try:
        return xs[n]
    except IndexError:
        return -1


def test_module_level_rebinding() -> None:
    assert len([1, 2]) == 5
    assert abs(-3) == 100
    assert region_bound_by_own_len([1, 2, 3]) == 1006
    assert frozen_list_measured_by_own_len() == -1


def test_local_rebinding() -> None:
    assert via_parameter(_mylen) == 42
    assert via_nested_def() == 7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_module_level_rebinding, test_module_level_rebinding.__name__)
    registry.add_test_method(test_local_rebinding, test_local_rebinding.__name__)
