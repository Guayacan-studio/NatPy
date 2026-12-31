# Patterns the checker rejects: each line's exact diagnostics (pattern-matching.md §2, §4 to §9).
from __future__ import annotations

import typing
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import assert_never


class Color(Enum):
    RED = 1
    GREEN = 2


class Other(Enum):
    RED = 1


class Shape:
    pass


@dataclass
class Circle(Shape):
    r: float


@dataclass
class Box[T]:
    item: T


def values(n: int, s: str, c: Color, t: tuple[int, int], xs: list[int]) -> None:
    match n:
        case "a":  # ERR this pattern never matches: a 'int' never equals a 'str'
            pass
        case None:  # ERR this pattern never matches: a 'int' is never None
            pass
        case True:  # ERR this pattern never matches: 'case True' tests identity, and the subject is 'int'
            pass
    match s:
        case 1:  # ERR this pattern never matches: a 'str' never equals a 'int'
            pass
        case [_, _]:  # ERR this pattern never matches: a 'str' is no sequence to a pattern
            pass
        case {"a": 1}:  # ERR this pattern never matches: a 'str' is no mapping
            pass
    match c:
        case Other.RED:  # ERR this pattern never matches: a 'Color' never equals a 'Other'
            pass
    match t:
        case (_, _, _):  # ERR this pattern never matches: a 'tuple[int, int]' has 2 items
            pass
        case (_, _, *_, _):  # ERR this pattern never matches: a 'tuple[int, int]' has 2 items
            pass
    match xs:
        case ["a"]:  # ERR this pattern never matches: a 'int' never equals a 'str'
            pass
    match n:
        case [1]:  # ERR this pattern never matches: a 'int' is no sequence
            pass


def containers(o: object, it: Iterable[int]) -> None:
    match o:
        case [_]:  # ERR a sequence pattern needs a subject whose type says that it is a sequence, and this one is 'object'
            pass
        case {}:  # ERR a mapping pattern needs a subject whose type says that it is a mapping, and this one is 'object'
            pass
    match it:
        case [_]:  # ERR a sequence pattern needs a subject whose type says that it is a sequence, and this one is
            pass


def classes(n: int, s: Shape, o: object) -> None:
    match n:
        case str():  # ERR this pattern never matches: a 'int' is no instance of it
            pass
    match o:
        case Box(_):  # ERR the subject's type 'object' does not say which 'Box' this pattern means
            pass
        case list():  # ERR the subject's type 'object' does not say which 'list' this pattern means
            pass
        case Missing():  # ERR name 'Missing' is not defined
            pass


def one_type(s: Shape, n: int) -> str:
    match s:
        case Circle(r=v):
            pass
        case _:
            v = "text"  # ERR incompatible type: 'str' is not assignable to 'float'
    return str(v)


def rest(c: Color, d: Color | None, b: bool, s: Shape) -> None:
    match c:
        case Color.RED:
            pass
        case _:
            assert_never(c)  # ERR assert_never() can be reached: no case takes Color.GREEN
    match d:
        case Color.RED:
            pass
        case Color.GREEN if b:
            pass
        case _:
            typing.assert_never(d)  # ERR assert_never() can be reached: no case takes Color.GREEN, None
    match b:
        case False:
            pass
        case _:
            assert_never(b)  # ERR assert_never() can be reached: no case takes True
    match s:
        case Circle():
            pass
        case _:
            assert_never(s)  # ERR assert_never() can be reached: no case takes values of type 'Shape'
    assert_never(s)  # ERR assert_never() can be reached
