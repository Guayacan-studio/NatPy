# Loops over tuples and what is no iterable, and unpacking what is no sequence: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from collections.abc import Iterator
from typing import ClassVar


class C:
    kind: ClassVar[int] = 1
    x: int
    items: list[int]

    def __init__(self, x: int = 0) -> None:
        self.x = x
        self.items: list[int] = []

    def m(self, a: int = 1) -> int:
        return self.x + a

    @property
    def p(self) -> int:
        return self.x

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


class D(C):
    def m(self, a: int = 1) -> int:
        return a


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v


def gen(n: int) -> Iterator[int]:
    yield n


class GivesList:
    def __iter__(self) -> list[int]:
        return [1]


def unpacked_values(u: tuple[()], q: tuple[int, int] | None, n: int) -> None:
    a, b = u  # ERR cannot unpack 0 tuple value(s) into 2 target(s)
    c, = ()  # ERR cannot unpack 0 tuple value(s) into 1 target(s)
    d, *e = 1, missing  # ERR name 'missing' is not defined
    f, g = []  # ERR cannot unpack a value of type 'list': only a tuple, a list or another sequence can be unpacked (tuple.md §4a)
    f, g = list()  # ERR cannot unpack a value of type 'list': only a tuple, a list or another sequence can be unpacked (tuple.md §4a)
    f, g = q  # ERR cannot unpack a value that may be None: 'tuple[int, int] | None' (narrow it with 'is not None' first)
    f, g = None  # ERR cannot unpack a value that may be None: 'None | None' (narrow it with 'is not None' first)
    f, g = missing  # ERR name 'missing' is not defined  # ERR cannot unpack a value whose type is not known
    f, g = n  # ERR cannot unpack a value of type 'int': only a tuple, a list or another sequence can be unpacked (tuple.md §4a)
    f, g = gen(1)  # ERR cannot unpack a value of type 'Generator[int]': only a tuple, a list or another sequence can be unpacked (tuple.md §4a)
    f, g = Box(1)  # ERR cannot unpack a value of type 'Box[int]': only a tuple, a list or another sequence can be unpacked (tuple.md §4a)


def unpacked_into_a_none(t: tuple[int, int]) -> None:
    a: None = None
    a, b = t  # ERR incompatible type: 'int' is not assignable to 'None'


def no_iterables(t: type, g: GivesList) -> None:
    for a in t:  # ERR 'type' object is not iterable
        pass
    for b in int:  # ERR 'type' object is not iterable
        pass
    for c in C:  # ERR 'type[C]' object is not iterable
        pass
    for d in g:
        print(d)


def targets_of_unknown_items() -> None:
    for [a, *b] in missing:  # ERR name 'missing' is not defined  # ERR cannot unpack a value whose type is not known
        print(a, b)
    for c, (d, e) in missing:  # ERR name 'missing' is not defined  # ERR cannot unpack a value whose type is not known
        print(c, d, e)
    for f in (missing, 1):  # ERR name 'missing' is not defined
        print(f)


def loops_store_into_what_was_declared(o: object, s: str, c: C, d: D, xs: list[int], f: float) -> None:
    for o in (1, "a", None):  # ERR the loop stores 'object | None' into 'o', which already holds 'object' -- use another name
        pass
    for s in ("a", None):  # ERR the loop stores 'str | None' into 's', which already holds 'str' -- use another name
        pass
    for c in (D(), 1):  # ERR the loop stores 'object' into 'c', which already holds 'C' -- use another name
        pass
    for d in (D(), C()):  # ERR the loop stores 'C' into 'd', which already holds 'D' -- use another name
        pass
    for xs in ([1], ["a"]):  # ERR the loop stores '_Sized' into 'xs', which already holds 'list[int]' -- use another name
        pass
    for f in (1, 2):
        pass


def displays_that_say_nothing() -> None:
    for a in ([], []):
        pass
    for b in (None, None):
        print(b)


def __main__() -> int:
    return 0
