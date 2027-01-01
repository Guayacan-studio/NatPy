# What CPython rejects in a pattern after parsing it, and what a class pattern names that its class has not: each line's
# exact diagnostics (pattern-matching.md §3, §6).
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Point:
    x: int
    y: int


@dataclass(match_args=False)
class Hidden:
    x: int


class Plain:
    x: int = 1


def shapes(n: int, p: Point, xs: list[int], d: dict[str, int], h: Hidden, q: Plain) -> None:
    match n:
        case 1 | x:  # ERR alternative patterns bind different names
            pass
    match n:
        case y | 2:  # ERR alternative patterns bind different names  # ERR name capture 'y' makes remaining alternatives unreachable
            pass
    match n:
        case (2 | _) as w:  # ERR wildcard makes remaining patterns unreachable
            pass
        case _:  # ERR wildcard makes remaining patterns unreachable
            pass
        case z:  # ERR name capture 'z' makes remaining patterns unreachable
            pass
        case 3:
            pass
    match xs:
        case [a, a]:  # ERR multiple assignments to name 'a' in pattern
            pass
        case [*b, 1, *c]:  # ERR multiple starred names in a sequence pattern
            pass
    match d:
        case {"k": 1, "k": 2}:  # ERR mapping pattern checks a duplicate key
            pass
    match p:
        case Point(x=1, x=2):  # ERR attribute name repeated in class pattern: 'x'
            pass
        case Point(1, x=2):  # ERR class pattern for 'Point' tests the attribute 'x' twice, by position and by name
            pass
        case Point(1, 2, 3):  # ERR 'Point' accepts 2 positional sub-patterns (3 given)
            pass
        case Point(z=1):  # ERR 'Point' object has no attribute 'z', which this pattern tests
            pass
        case str(1, 2):  # ERR 'str' accepts 1 positional sub-pattern (2 given)
            pass
    match h:
        case Hidden(1):  # ERR 'Hidden' takes no positional sub-patterns
            pass
    match q:
        case Plain(1):  # ERR 'Plain' takes no positional sub-patterns
            pass
        case ValueError(1):  # ERR 'ValueError' accepts 0 positional sub-patterns (1 given)
            pass


class Failure(ValueError):
    pass


class Bare(object):
    pass


def lookups(b: Bare, f: Failure) -> None:
    match b:
        case Bare(nope=1):  # ERR 'Bare' object has no attribute 'nope', which this pattern tests
            pass
    match f:
        case Failure(1):  # ERR 'Failure' takes no positional sub-patterns
            pass
