# natpy-test: kind=case expect=run
# summary: `+` and `*` of fixed tuples, alone, by a constant or a run-time count, and next to a `tuple[T, ...]`; `type(x) is C`
#   narrows x to C
# exercises: 02-runtime-library/tuple.md, 01-type-system/nullability.md
from __future__ import annotations

from test_registry import ITestRegistry


class Shape:
    side: int

    def __init__(self, side: int) -> None:
        self.side = side


class Square(Shape):
    diag: int = 7


def area(s: Shape, o: object) -> int:
    n = 0
    if type(s) is Square:
        n += s.diag
    if type(s) != Square:
        n += 100
    else:
        n += s.diag
    if type(o) is int:
        n += o
    if type(o) is str and len(o) > 1:
        n += 1000
    return n


def rep(n: int) -> tuple[int, ...]:
    return (1, 2) * n


def test_exact_class_narrows() -> None:
    assert area(Square(1), 5) == 19 and area(Shape(2), "ab") == 1100


def test_tuple_sums() -> None:
    row = (0,) * 3
    pair = (1, "a") + (2.5,)
    assert row == (0, 0, 0) and pair == (1, "a", 2.5) and pair[2] == 2.5
    assert 2 * (1, "x") == (1, "x", 1, "x") and () + (1,) == (1,)
    assert rep(3) == (1, 2, 1, 2, 1, 2) and (1,) + rep(2) == (1, 1, 2, 1, 2) and rep(1) + (5, 6) == (1, 2, 5, 6)
    cells: tuple[int, ...] = (0,) * 3
    assert len(cells) == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_exact_class_narrows, test_exact_class_narrows.__name__)
    registry.add_test_method(test_tuple_sums, test_tuple_sums.__name__)
