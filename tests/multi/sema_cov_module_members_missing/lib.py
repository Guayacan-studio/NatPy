from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict

from cython.libc.stdint import uint8_t
from decorators import logged

type Row = list[int]
type Pairs[T] = list[tuple[T, T]]


class Square:
    side: int

    def __init__(self, side: int) -> None:
        self.side = side

    def __lt__(self, o: Square) -> bool:
        return self.side < o.side


@logged
def narrow(n: uint8_t) -> int:
    return n
