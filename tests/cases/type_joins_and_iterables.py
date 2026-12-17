# natpy-test: kind=case expect=run
# summary: values of different types meeting in one slot take their join -- a ternary of two
#   sibling classes is their common base, a ternary/display of unrelated types is `object` (boxed,
#   printing as CPython does); a comprehension over `range` types its variable as `int`; `sum`
#   takes any iterable of int or float, a generator included
# exercises: 04-compiler-internals/pipeline.md (S5 type checking), 02-runtime-library/collections.md §10
from __future__ import annotations

from typing import Iterator

from test_registry import ITestRegistry


class Shape:
    def name(self) -> str:
        return "shape"


class Square(Shape):
    def name(self) -> str:
        return "square"


class Circle(Shape):
    def name(self) -> str:
        return "circle"


def pick(flag: bool) -> str:
    s = Square() if flag else Circle()
    return s.name()


def numbers() -> Iterator[int]:
    yield 1
    yield 2
    yield 3


def test_ternary_join() -> None:
    assert pick(True) == "square"
    assert pick(False) == "circle"
    mixed_t = 1 if pick(True) == "square" else "one"
    mixed_f = 1 if pick(False) == "square" else "one"
    assert str(mixed_t) == "1"
    assert str(mixed_f) == "one"


def test_display_and_comprehension_join() -> None:
    shapes = [Square(), Circle()]
    assert [s.name() for s in shapes] == ["square", "circle"]
    by_index = {i: (Square() if i % 2 == 0 else Circle()) for i in range(3)}
    assert [by_index[i].name() for i in range(3)] == ["square", "circle", "square"]
    squares = {i: i * i for i in range(4)}
    assert squares[3] == 9
    anything = [1, "a"]
    assert str(anything) == "[1, 'a']"


def test_sum_iterables() -> None:
    assert sum(numbers()) == 6
    assert sum(n * 0.5 for n in numbers()) == 3.0
    assert sum([1, 2, 3]) == 6
    assert sum([1.5, 2.5]) == 4.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_ternary_join, test_ternary_join.__name__)
    registry.add_test_method(test_display_and_comprehension_join, test_display_and_comprehension_join.__name__)
    registry.add_test_method(test_sum_iterables, test_sum_iterables.__name__)
