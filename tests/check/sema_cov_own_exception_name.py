# An exception class that hides the builtin of its name: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from typing import Callable


class ValueError(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(str(code))


def own_class_is_the_callable() -> None:
    a: Callable[[int], ValueError] = ValueError
    b = a(1)


def not_the_builtin_one() -> None:
    a: Callable[[str], ValueError] = ValueError  # ERR incompatible type: 'str' is not assignable to 'int'


def __main__() -> int:
    return 0
