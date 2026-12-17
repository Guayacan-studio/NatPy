# natpy-test: kind=case expect=run
# summary: `iterable or []` keeps the element type, a shared interface joins narrower than object, and an inherited generic field is substituted through the base chain
# exercises: 01-type-system/generics.md, 03-semantics/generic-variance.md, 02-runtime-library/collections.md

from __future__ import annotations
from collections.abc import Iterable, Sequence
from test_registry import ITestRegistry


class bif__Row:
    height: int

    def __init__(self, height: int) -> None:
        self.height = height


class bif__Grid:
    __rows: list[bif__Row]
    __both: list[bif__Row]

    def __init__(self, rows: Iterable[bif__Row] | None = None, extra: Iterable[bif__Row] | None = None) -> None:
        self.__rows = list(rows or [])
        self.__both = list(extra or [bif__Row(9)])

    def count(self) -> int:
        return len(self.__rows)

    def both(self) -> int:
        return len(self.__both)


class bif__Base[T: (float, int)]:
    _frames: Sequence[tuple[int, T]]

    def __init__(self, frames: Sequence[tuple[int, T]]) -> None:
        self._frames = frames

    def total(self, frames: Sequence[tuple[int, T]]) -> int:
        return len(frames)


class bif__FloatDerived(bif__Base[float]):
    def __init__(self, frames: Sequence[tuple[int, float]]) -> None:
        super().__init__(frames)
        self._frames = frames

    def run(self) -> int:
        return self.total(self._frames)


def test_or_empty_literal() -> None:
    assert bif__Grid().count() == 0
    assert bif__Grid([bif__Row(1), bif__Row(2)]).count() == 2
    assert bif__Grid(None, None).both() == 1
    assert bif__Grid(None, [bif__Row(1), bif__Row(2)]).both() == 2


def test_inherited_generic_field() -> None:
    assert bif__FloatDerived([(1, 2.0), (2, 3.0)]).run() == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_or_empty_literal, test_or_empty_literal.__name__)
    registry.add_test_method(test_inherited_generic_field, test_inherited_generic_field.__name__)
