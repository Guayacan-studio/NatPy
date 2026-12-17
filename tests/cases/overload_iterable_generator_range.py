# natpy-test: kind=case expect=run
# summary: overload selection between `int` and `Iterable[int]` for a range, a generator expression, a generator-function result and a list, plus a union-expanded parameter fed the same iterables
# exercises: 03-semantics/functions-and-calls.md §11, 01-type-system/unions.md, 03-semantics/control-flow.md §3

from __future__ import annotations

from typing import Iterable, Iterator, overload

from test_registry import ITestRegistry


@overload
def total(x: int) -> int: ...
@overload
def total(x: Iterable[int]) -> int: ...
def total(x: int | Iterable[int]) -> int:
    if isinstance(x, int):
        return x
    s = 0
    for v in x:
        s += v
    return s


def first_or_self(x: int | Iterable[int]) -> int:
    if isinstance(x, int):
        return x
    for v in x:
        return v
    return -1


def evens(n: int) -> Iterator[int]:
    for i in range(n):
        yield i * 2


def test_overload_int_vs_iterable() -> None:
    assert total(5) == 5
    assert total(range(4)) == 6
    assert total(range(1, 10, 3)) == 1 + 4 + 7
    assert total(i * 2 for i in range(4)) == 12
    assert total(evens(4)) == 12
    assert total([1, 2, 3]) == 6
    assert total(iter([4, 5])) == 9
    assert total(x for x in range(0)) == 0


def test_union_param_with_iterables() -> None:
    assert first_or_self(7) == 7
    assert first_or_self(range(3, 6)) == 3
    assert first_or_self(evens(3)) == 0
    assert first_or_self(x + 1 for x in range(5)) == 1
    assert first_or_self(range(0)) == -1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_overload_int_vs_iterable, test_overload_int_vs_iterable.__name__)
    registry.add_test_method(test_union_param_with_iterables, test_union_param_with_iterables.__name__)
