# natpy-test: kind=case expect=run
# summary: a comprehension that iterates a generator method called with arguments (set literals, a keyword-only
#   argument) and whose condition calls a method with computed arguments. The call's evaluation-order hoist made the
#   range-for's range-init an immediately invoked lambda inside the comprehension's own lambda, which MSVC rejects
#   with C2011 ("<lambda_1>: 'class' type redefinition"); the generator is now bound to a local before the loop.
# exercises: 03-semantics/control-flow.md, 03-semantics/generators.md
from __future__ import annotations
from collections.abc import Iterable

from test_registry import ITestRegistry


class Cell:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y


class Grid:
    _blocked: set[int]

    def __init__(self) -> None:
        self._blocked = {4, 9}

    def cells(self, *, kinds: set[int] | None = None, other: set[int] | None = None) -> Iterable[Cell]:
        n: int = 0
        while n < 12:
            if kinds is None or n % 3 in kinds:
                if other is None or n % 2 in other:
                    yield Cell(n, n * 2)
            n += 1

    def blocked(self, a: int, b: int) -> bool:
        return a in self._blocked or b in self._blocked

    def free_positions(self) -> list[int]:
        return [
            c.x
            for c in self.cells(kinds={0, 1}, other={0, 1})
            if not self.blocked(c.x * 1, c.x + 0)
        ]

    def free_set(self) -> set[int]:
        return {c.y for c in self.cells(kinds={0, 2}) if not self.blocked(c.x + 0, c.y * 1)}

    def free_map(self) -> dict[int, int]:
        return {c.x: c.y for c in self.cells(other={0}) if not self.blocked(c.x - 0, c.y + 0)}


def test_comprehension_over_generator_call_with_arguments() -> None:
    g = Grid()
    assert g.free_positions() == [0, 1, 3, 6, 7, 10]
    assert g.free_set() == {0, 6, 10, 12, 16, 22}
    assert sorted(g.free_map().keys()) == [0, 6, 8, 10]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_comprehension_over_generator_call_with_arguments,
        test_comprehension_over_generator_call_with_arguments.__name__,
    )
