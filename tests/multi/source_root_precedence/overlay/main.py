from __future__ import annotations

import settings
import shapes
import tools.calc
from shapes import SIDES, Square, area
from shapes.square import NAME
from tools.calc import twice
from tools.calc.deep import thrice


def __main__() -> int:
    assert settings.ORIGIN == "overlay"
    assert SIDES == 4
    assert shapes.SIDES == 4
    assert Square(3).side == 3
    assert area(Square(3)) == 9
    assert NAME == "square"
    assert twice(2) == 4
    assert tools.calc.ORIGIN == "package"
    assert thrice(2) == 6
    print(settings.ORIGIN, tools.calc.ORIGIN)
    return 0
