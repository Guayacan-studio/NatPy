from __future__ import annotations
from enum import StrEnum


# A bare `StrEnum` parameter is an ordinary `str` slot once erased
# (value-vs-reference.md §7), so any StrEnum class satisfies it with no
# template and no boxing.
def label(m: StrEnum) -> str:
    return m + "!"
