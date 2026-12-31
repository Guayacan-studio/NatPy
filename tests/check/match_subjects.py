# Patterns whose subject, class or key rules them out, and what `assert_never` and a renamed capture say (pattern-matching.md
# §4 to §9).
from __future__ import annotations

import typing_extensions
from dataclasses import dataclass
from enum import Enum


class Color(Enum):
    RED = 1
    BLUE = 2


class Shape[T]:
    pass


@dataclass
class Box[T](Shape[T]):
    item: T


class IntShape[T](Shape[int]):
    pass


class PairShape[T](Shape[tuple[T, T]]):
    pass


class ListShape[T](Shape[list[T]]):
    pass


def open_arguments(a: Shape[int], b: Shape[str], c: Shape[tuple[int, str]], d: Shape[dict[int, int]], e: Shape[tuple[int]]) -> None:
    match a:
        case IntShape():  # ERR the subject's type 'Shape[int]' does not say which 'IntShape' this pattern means
            pass
    match b:
        case IntShape():  # ERR the subject's type 'Shape[str]' does not say which 'IntShape' this pattern means
            pass
    match c:
        case PairShape():  # ERR the subject's type 'Shape[tuple[int, str]]' does not say which 'PairShape' this pattern means
            pass
    match d:
        case ListShape():  # ERR the subject's type 'Shape[dict[int, int]]' does not say which 'ListShape' this pattern means
            pass
    match e:
        case PairShape():  # ERR the subject's type 'Shape[tuple[int]]' does not say which 'PairShape' this pattern means
            pass


def broken_subjects() -> None:
    match undefined:  # ERR name 'undefined' is not defined
        case Box(1):
            pass
        case [1]:
            pass
        case None:
            pass
        case 3:
            pass
    match Missing.x:  # ERR name 'Missing' is not defined
        case {}:
            pass


def nones() -> None:
    match None:
        case [_]:  # ERR this pattern never matches: a None is no sequence
            pass
        case 1:
            pass
        case None:
            pass


def unbounded[T](x: T) -> None:
    match x:
        case [_]:  # ERR a sequence pattern needs a subject whose type says that it is a sequence
            pass


def keys(d: dict[str, int], n: int, c: Color) -> None:
    match d:
        case {1: _}:  # ERR this pattern never matches: a 'dict[str, int]' has no 'int' key
            pass
    match n:
        case False:  # ERR this pattern never matches: 'case False' tests identity, and the subject is 'int'
            pass
    match c:
        case Missing(1):  # ERR name 'Missing' is not defined
            pass
        case typing_extensions.Missing():  # ERR module 'typing_extensions' has no attribute 'Missing'
            pass


def never(c: Color, d: Color) -> None:
    match c:
        case Color.RED:
            pass
        case _:
            typing_extensions.assert_never(d)  # ERR assert_never() can be reached
    typing_extensions.assert_never(pick(c))  # ERR assert_never() can be reached


def pick(c: Color) -> Color:
    return c


def two_types(s: Shape[int], o: object) -> int:
    match o:
        case int(v):
            v = "text"  # ERR incompatible type: 'str' is not assignable to 'int'
        case str(v):
            v = 1  # ERR incompatible type: 'int' is not assignable to 'str'
    match s:
        case Box(w):
            return w.nothing  # ERR 'int' object has no attribute 'nothing'
        case Shape() as w:
            return w.nothing  # ERR 'Shape[int]' object has no attribute 'nothing'


def star_subject(xs: list[int]) -> None:
    match *xs, 1:
        case _:
            pass
    match ():
        case ():
            pass


def attributes(e: AppError) -> None:
    match e:
        case AppError(nope=1):  # ERR 'AppError' object has no attribute 'nope'
            pass


class AppError(ValueError):
    code: int = 0


def members(c: Color) -> None:
    match c:
        case Color(nope=1):  # ERR 'Color' object has no attribute 'nope'
            pass


class Outer:
    inner: int = 0


def dotted(n: int | None, d: dict[str, int] | None) -> None:
    match n:
        case Missing.VALUE:  # ERR name 'Missing' is not defined
            pass
    match d:
        case Outer.inner.C():  # ERR 'C' is not a class of a module here
            pass
        case Outer.C():  # ERR 'C' is not a class of a module here
            pass


def bounded_key[M: dict[str, int]](m: M) -> None:
    match m:
        case {1: _}:  # ERR this pattern never matches
            pass


def display(n: int, m: int) -> None:
    match n, m:
        case (_,):  # ERR this pattern never matches: a 'tuple[int, int]' has 2 items
            pass
        case _:
            pass


def declares_nonlocal(o: object) -> None:
    v = 0

    def inner() -> None:  # ERR closures cannot mutate a captured outer variable
        nonlocal v
        v = 1

    match o:
        case int(w):
            print(w)
        case str(w):
            print(w)
