# natpy-test: kind=native-only expect=run
# summary: a @value_type parameter is a `const T&` that the callee writes through on its own copy: a field store or
#   augmented store on a non-frozen @value_type parameter, in a free function and in a method, never reaches the
#   caller's variable, a module global or a field. kind=native-only because a non-frozen @value_type has value
#   semantics -- each binding holds its own copy -- where CPython's dataclass is one shared, mutable object, so the
#   caller would see the write there.
# exercises: 01-type-system/value-vs-reference.md §4a
# expect-stdout: 9.0 1.0 2.0
# expect-stdout: 21.0 1.0
# expect-stdout: 11.0 5.0

from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type


@dataclass
@value_type
class Cell:
    v: float
    w: float
    z: float


def bump(c: Cell) -> float:
    c.v += 1.0
    c.w = c.v * 2.0
    return c.v + c.w + c.z


G_CELL: Cell = Cell(1.0, 0.0, 0.0)


class Grid:
    cell: Cell

    def __init__(self) -> None:
        self.cell = Cell(5.0, 0.0, 0.0)

    def poke(self, c: Cell) -> float:
        c.v = c.v + 6.0
        return c.v


def __main__() -> int:
    local = Cell(1.0, 2.0, 3.0)
    print(bump(local), local.v, local.w)
    print(bump(Cell(4.0, 0.0, 10.0)) - 4.0, G_CELL.v + 0.0 * bump(G_CELL))
    g = Grid()
    print(g.poke(g.cell), g.cell.v)
    return 0
