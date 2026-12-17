from __future__ import annotations
from vectors_mod import Point2D
from widget_mod import Widget


def __main__() -> int:
    w = Widget()
    assert w.margin.x == 0.25
    assert w.margin.y == 0.25

    w2 = Widget(Point2D(1.0, 2.0))
    assert w2.margin.x == 1.0
    assert w2.margin.y == 2.0
    return 0
