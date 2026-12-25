from __future__ import annotations

from .copy import clone, deepcopy


def use() -> int:
    return deepcopy(1) + clone(2) + len("ab")
