# The leaf of the chain: every class kind the importers below mention, one way or another.
from __future__ import annotations
from dataclasses import dataclass
from enum import IntEnum
from natpy import value_type
from a_impl import Z


class X:
    v: int
    count: int

    def __init__(self, v: int) -> None:
        self.v = v
        self.count = 0

    def bump(self) -> int:
        self.count += 1
        return self.v + self.count


class Gadget:
    def power(self) -> int:
        return 1


class Turbo(Gadget):
    def power(self) -> int:
        return 10


@value_type
@dataclass(frozen=True)
class Pt:
    x: int = 0
    y: int = 0


class Color(IntEnum):
    RED = 1
    BLUE = 2


@dataclass
class Rec:
    label: int = 0


class Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value


class Fault(Exception):
    pass
