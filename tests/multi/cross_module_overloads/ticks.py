from __future__ import annotations

from dataclasses import dataclass
from typing import overload

from natpy import value_type


@value_type
@dataclass(frozen=True)
class Ticks:
    us: int

    @overload
    def __truediv__(self, other: Ticks) -> float: ...
    @overload
    def __truediv__(self, other: int) -> Ticks: ...
    @overload
    def __truediv__(self, other: float) -> Ticks: ...
    def __truediv__(self, other: Ticks | int | float) -> float | Ticks:
        if isinstance(other, Ticks):
            return self.us / other.us
        if isinstance(other, int):
            return Ticks(self.us // other)
        return Ticks(round(self.us / other))

    @overload
    def __rmul__(self, other: int) -> Ticks: ...
    @overload
    def __rmul__(self, other: float) -> Ticks: ...
    def __rmul__(self, other: int | float) -> Ticks:
        if isinstance(other, int):
            return Ticks(self.us * other)
        return Ticks(round(self.us * other))


@overload
def tag(x: int) -> str: ...
@overload
def tag(x: str) -> str: ...
def tag(x: int | str) -> str:
    if isinstance(x, int):
        return "int:" + str(x)
    return "str:" + x


class Box:
    @overload
    def put(self, v: int) -> int: ...
    @overload
    def put(self, v: str) -> str: ...
    def put(self, v: int | str) -> int | str:
        if isinstance(v, int):
            return v * 2
        return "text"
