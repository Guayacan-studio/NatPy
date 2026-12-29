from __future__ import annotations
from typing import Final

# The module-level Final constant that `Base.__init__`'s `max_width` defaults to.
_INT_H_MAX: Final[int] = 1073741823


class Base:
    min_width: int
    max_width: int

    def __init__(self, min_width: int = 0, max_width: int = _INT_H_MAX) -> None:
        self.min_width = min_width
        self.max_width = max_width
