from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type

@dataclass(frozen=True)
@value_type
class V:
    x: float
    y: float

type Pair = tuple[V, V]
type Tri = tuple[V, V, V]
type Num = float
type Names = list[str]
type Box[T] = list[T]

def mid(p: Pair) -> V:
    return V((p[0].x + p[1].x) / 2, (p[0].y + p[1].y) / 2)
