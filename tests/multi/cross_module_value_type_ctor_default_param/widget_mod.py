# The class whose constructor has a non-scalar default: `Point2D` is imported
# from vectors_mod.py, and the default value is a CALL to its constructor with
# args (`Point2D(0.25, 0.25)`), not just a bare Name reference to a constant.
# This is emitted into widget_mod.h's class declaration -- a different C++
# namespace than vectors_mod.h, where `Point2D` actually lives -- so the
# default-value expression must be fully qualified the same way the parameter's
# TYPE right next to it already is.
from __future__ import annotations
from vectors_mod import Point2D


class Widget:
    margin: Point2D

    def __init__(self, margin: Point2D = Point2D(0.25, 0.25)) -> None:
        self.margin = margin
