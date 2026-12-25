# A class of the module's own called like a builtin: its call is no display (testing.md §4).
from __future__ import annotations


class dict:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a


def called_with_a_display() -> None:
    x = dict({})  # ERR incompatible type: 'dict' is not assignable to 'int'
    y = dict([])  # ERR incompatible type: 'list' is not assignable to 'int'


def __main__() -> int:
    return 0
