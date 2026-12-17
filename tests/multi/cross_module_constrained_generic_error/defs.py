# `cross_module_constrained_generic_error`: the same constrained generic class as
# `cross_module_constrained_generic` (generics.md §6); the entry module instantiates it with
# a type outside its set, so the rejection must come from the constraint set read back from
# this module's .ntpi interface, not from an outline the consumer can't see.
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@value_type
@dataclass(frozen=True)
class Vec2:
    x: float = 0.0
    y: float = 0.0


class KeyFrames[TVal: (float, Vec2)]:
    start: TVal
    end: TVal

    def __init__(self, start: TVal, end: TVal) -> None:
        self.start = start
        self.end = end
