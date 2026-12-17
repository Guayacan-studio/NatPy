# Closures capture by value (documented, user-manual rule 8), so the classic late-binding loop silently differs.
# CPython prints: [2, 2, 2]
# NatPy prints:   [0, 1, 2]
from __future__ import annotations
from typing import Callable


def __main__() -> int:
    fs: list[Callable[[], int]] = []
    for i in range(3):
        fs.append(lambda: i)
    print([f() for f in fs])
    return 0
