# Entry module: every spelling that reaches a nested module.
from __future__ import annotations

import shapes.circle
import shapes.util.maths
import shapes.circle as sc
from shapes import circle
from shapes.util import maths as m


def make(radius: int) -> shapes.circle.Circle:
    return shapes.circle.Circle(radius)


def __main__() -> int:
    assert shapes.circle.double(4) == 8
    assert shapes.util.maths.triple(2) == 6
    assert shapes.util.maths.SCALE == 10
    assert shapes.circle.UNIT == 1
    assert sc.double(5) == 10
    assert circle.double(6) == 12
    assert m.triple(3) == 9
    assert make(2).area() == 12
    assert sc.Circle(1).area() == 3
    return 0
