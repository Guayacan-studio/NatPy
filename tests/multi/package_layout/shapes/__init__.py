from __future__ import annotations
from . import sides
from .area import origin


def describe() -> str:
    return origin() + " " + str(sides.count())
