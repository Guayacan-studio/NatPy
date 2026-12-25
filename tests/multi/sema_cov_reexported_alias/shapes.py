from __future__ import annotations


type Pair[T] = tuple[T, T]
type Name = str


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v
