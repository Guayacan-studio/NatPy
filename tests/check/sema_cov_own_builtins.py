# Module variables called like Python's builtins (testing.md §4).
from __future__ import annotations

from typing import Callable


BaseException: int = 3
len: int = 1


def reads() -> None:
    a: str = BaseException  # ERR incompatible type: 'int' is not assignable to 'str'
    b = len.nope  # ERR 'int' object has no attribute 'nope'
    c: Callable[[int], int] = lambda BaseException: BaseException + 1


def __main__() -> int:
    return 0
