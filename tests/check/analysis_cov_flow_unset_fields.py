# Fields that `__init__` leaves unset: each line's diagnostics.
from __future__ import annotations

from dataclasses import dataclass


class Box[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []


# The default of a generic dataclass's field is what its synthesized `__init__` passes, and this one is written by hand.
@dataclass
class Generic[T]:
    box: Box[T] = Box()

    def __init__(self) -> None:
        pass  # ERR field 'box' of class 'Generic' is not assigned on every path through '__init__'


def __main__() -> int:
    return 0
