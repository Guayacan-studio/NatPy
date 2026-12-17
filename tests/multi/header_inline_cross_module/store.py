# Part of the multi-module test project `header_inline_cross_module`: every member below is @__inline__, so the
# importing module compiles its body from this module's header.
from __future__ import annotations

from dataclasses import dataclass

from natpy import __emit_cpp__, __inline__, value_type

import util

limit: int = 100


@value_type
@dataclass(frozen=True)
class Span:
    start: int
    stop: int

    @__inline__
    def length(self) -> int:
        __emit_cpp__('// glue statement inside an inline value-type method')
        return self.stop - self.start

    @__inline__
    @property
    def middle(self) -> int:
        return (self.start + self.stop) // 2


class Meter:
    gauge: util.Gauge

    def __init__(self, level: int) -> None:
        self.gauge = util.Gauge(level)

    @__inline__
    @property
    def reading(self) -> int:
        return util.clamp(self.gauge.read(), 0, limit)

    @__inline__
    def raise_by(self, amount: int) -> int:
        self.gauge.level += amount
        return self.reading

    @__inline__
    @staticmethod
    def doubled(value: int) -> int:
        return value * 2


@__inline__
def total(spans: list[Span]) -> int:
    result = 0
    for s in spans:
        result += s.length()
    return result
