from __future__ import annotations
from typing import overload
@overload
def half(x: float) -> float: ...
@overload
def half(x: int) -> int: ...
def half(x: float | int) -> float | int:
    return x
