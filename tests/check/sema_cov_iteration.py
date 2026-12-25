# Loops over tuples and what is no iterable, and unpacking what is no sequence: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from collections.abc import Iterable, Iterator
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


class GivesList:
    def __iter__(self) -> list[int]:
        return [1]


class HoldsNone:
    n: None


class OnlyItems:
    def __getitem__(self, i: int) -> int:
        return i


def gen(n: int) -> Iterator[int]:
    yield n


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
    c = HoldsNone()
    c.n, b = t  # ERR incompatible type: 'int' is not assignable to 'None'


class TakesStart:
    def __iter__(self, start: int) -> Iterator[int]:
        yield start


def iterates_with_argument(x: TakesStart) -> Iterator[int]:
    for a in x:  # ERR 'TakesStart' object is not iterable: its '__iter__' must take nothing but 'self' and return an 'Iterator[T]'
        pass
    b = [c for c in x]  # ERR 'TakesStart' object is not iterable: its '__iter__' must take nothing but 'self' and return an 'Iterator[T]'
    d = [*x]  # ERR cannot unpack a value of type 'TakesStart' with '*' in a display: it has no known element type
    yield from x  # ERR 'TakesStart' object is not iterable: its '__iter__' must take nothing but 'self' and return an 'Iterator[T]'


def no_iterables(t: type, g: GivesList, i: OnlyItems, r: range | None, o: object) -> None:
    for e in i:  # ERR 'OnlyItems' object is not iterable: '__getitem__' alone does not make it one here, declare '__iter__'
        pass
    for f in r:  # ERR cannot iterate over a possibly-None value of type 'range | None': narrow it first ('if x is not None:' or 'assert x is not None')
        pass
    for h in type(o):  # ERR 'type' object is not iterable
        pass
    for j in KeyError:  # ERR 'type' object is not iterable
        pass
    for k in list:
        pass
    *m = r  # ERR unsupported assignment target: expected a name, an attribute, a subscript or a tuple/list of targets (control-flow.md §1b)
    for a in t:  # ERR 'type' object is not iterable
        pass
    for b in int:  # ERR 'type' object is not iterable
        pass
    for c in C:  # ERR 'type[C]' object is not iterable
        pass
    for d in g:  # ERR 'GivesList' object is not iterable: its '__iter__' must take nothing but 'self' and return an 'Iterator[T]'
        print(d)


def maybe_none_into_a_none(n: None, u: int | None) -> None:
    for n in [u]:  # ERR the loop stores 'int | None' into 'n', which already holds 'None' -- use another name
        pass


def starred_alone(xs: list[int]) -> None:
    *a = xs  # ERR unsupported assignment target: expected a name, an attribute, a subscript or a tuple/list of targets (control-flow.md §1b)
    for *b in xs:  # ERR unsupported 'for' loop target: expected a name, an attribute, a subscript or a tuple/list of targets (control-flow.md §1b)
        pass


def items_without_type(xs: list[int]) -> None:
    a = {x: missing for x in xs}  # ERR name 'missing' is not defined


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


def loops_into_narrower_slots[T](a: Iterable[C], b: T, c: C, n: None, u: T | None) -> None:
    for a in ([D()], [D()]):  # ERR the loop stores 'list[D]' into 'a', which already holds '_Iterable[C]' -- use another name
        pass
    for a in [[D()]]:
        pass
    for b in [1]:  # ERR the loop stores 'int' into 'b', which already holds 'T' -- use another name
        pass
    for c in [None]:  # ERR the loop stores '_NoneType' into 'c', which already holds 'C' -- use another name
        pass
    for c in missing:  # ERR name 'missing' is not defined
        pass
    for n in [1]:  # ERR the loop stores 'int' into 'n', which already holds 'None' -- use another name
        pass
    for n in [u]:  # ERR the loop stores 'T | None' into 'n', which already holds 'int' -- use another name
        pass
    for u in [b]:  # ERR the loop stores 'int' into 'u', which already holds 'T | None' -- use another name
        pass
    for z in ([] for _ in [1]):  # ERR cannot infer element type of empty list literal '[]' -- add an explicit annotation, e.g. 'x: list[int] = []'
        pass
    y: list[int] = []
    for y in ([] for _ in [1]):  # ERR the loop stores 'list' into 'y', which already holds 'list[int]' -- use another name
        pass
    for c.x, w in missing:  # ERR name 'missing' is not defined  # ERR cannot unpack a value whose type is not known
        pass


def tuples_of_none[T](t: tuple[None, None], x: T, xs: list[T], n: int, m: None, o: object | None, i: object) -> None:
    for x in xs:
        pass
    for m in t:
        pass
    for o in t:
        pass
    for i in t:
        pass
    for n in t:  # ERR the loop stores '_NoneType' into 'n', which already holds 'int' -- use another name
        pass


def displays_that_say_nothing() -> None:
    for a in ([], []):
        pass
    for b in (None, None):
        print(b)
    for c in (tuple(), gen(1)):
        print(c)
    for d in ({}, gen(1)):
        print(d)
    for e in ({}, tuple()):  # ERR incompatible type: 'tuple[dict, _VarTuple]' is not assignable to 'tuple[_VarTuple[object], _VarTuple[object]]'
        print(e)


def __main__() -> int:
    return 0
