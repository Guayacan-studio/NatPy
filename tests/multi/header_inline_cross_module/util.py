# Part of the multi-module test project `header_inline_cross_module`: a third module an inline body reaches.
from __future__ import annotations


class Gauge:
    level: int

    def __init__(self, level: int) -> None:
        self.level = level

    def read(self) -> int:
        return self.level


def clamp(value: int, low: int, high: int) -> int:
    if value < low:
        return low
    if value > high:
        return high
    return value
