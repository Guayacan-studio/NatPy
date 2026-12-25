from __future__ import annotations

from typing import Final


def len(t: tuple[int, int]) -> int:
    return t[0] * 100


T: Final[tuple[int, int]] = (3, 4)
N: Final = len(T)
