# Consuming module: builds `shapes`' dataclasses skipping defaulted middle fields.
from __future__ import annotations
from shapes import Cell, Layout, describe


class Panel(Layout):
    def area(self) -> int:
        return self.width * len(self.cells)


def __main__() -> int:
    a = Layout("a", visible=False)
    b = Layout(name="b", cells=[Cell(1)])
    assert a.width == 12
    assert a.style.weight == 3
    assert a.style is b.style
    assert len(a.cells) == 0
    assert a.cells is not b.cells
    assert list(a.tags) == ["a", "b"]
    assert not a.visible
    assert b.visible
    p = Panel("p", cells=[Cell(2, 1), Cell(3)])
    assert p.area() == 24
    assert describe(suffix="!") == "p12!"
    table: dict[Cell, str] = {Cell(1, 2): "x"}
    assert table[Cell(1, 2)] == "x"
    assert Cell(1) == Cell(1, 0)
    assert Cell(1) in b.cells
    assert Layout("z") == Layout("z", width=12)
    print("ok")
    return 0
