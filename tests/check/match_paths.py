# What a `match` leaves undone on some path: each line's exact diagnostics (pattern-matching.md §8, §9).
from __future__ import annotations

from enum import Enum


class Color(Enum):
    RED = 1
    GREEN = 2


def unbound(n: int) -> int:
    match n:
        case 1 as x:
            pass
        case 2:
            pass
    return x  # ERR local variable 'x' is possibly unbound


def no_return(c: Color | None) -> int:  # ERR without returning a value; its last 'match' has no case for Color.GREEN, None
    match c:
        case Color.RED:
            return 1


def only_a_docstring() -> int:  # ERR 'only_a_docstring' can reach the end of its body without returning a value
    """Ends in no `match`."""


def no_return_in_a_case(c: Color) -> int:  # ERR 'no_return_in_a_case' can reach the end of its body without returning a value
    match c:
        case Color.RED:
            return 1
        case Color.GREEN:
            pass
