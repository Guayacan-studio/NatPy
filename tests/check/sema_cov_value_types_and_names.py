# Stores into copies of a value type, names of Python's builtins NatPy has not, constants: exact diagnostics (testing.md §4).
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Sequence
from cython.libcpp import vector
from dataclasses import dataclass, field
from typing import Callable

from natpy import value_type


@value_type
@dataclass
class Point:
    x: int
    y: int = 0

    def move(self) -> None:
        self.x = 1  # ERR a @value_type method cannot assign 'self.x': 'Point' is a value, and its methods run on it read-only; return a new value instead
        self.y += 1  # ERR a @value_type method cannot assign 'self.y': 'Point' is a value, and its methods run on it read-only; return a new value instead

    def other(self, p: Point) -> None:
        p.x = 1

    @staticmethod
    def still(p: Point) -> None:
        p.x = 1


@value_type
@dataclass
class Segment:
    a: Point
    b: Point


@dataclass(frozen=True)
class Frozen:
    a: int

    def set(self) -> None:
        self.a = 2  # ERR cannot assign to field 'a': 'Frozen' is a frozen dataclass; build a changed copy with dataclasses.replace(...)


class Owner:
    p: Point
    s: Segment

    def __init__(self) -> None:
        self.p = Point(1)
        self.s = Segment(Point(1), Point(2))
        self.p.x = 2

    @property
    def q(self) -> Point:
        return self.p

    def get(self) -> Point:
        return self.p


class Row:
    def __getitem__(self, i: int) -> Point:
        return Point(i)

    def segment(self) -> Segment:
        return Segment(Point(1), Point(2))


@value_type
@dataclass(frozen=True)
class Endless:
    a: tuple[Endless, int]  # ERR the @value_type 'Endless' holds itself by value through 'a', without end: hold it in a list, or make it an ordinary class
    b: Point


@value_type
@dataclass
class There:
    a: Back | None  # ERR the @value_type 'There' holds itself by value through 'a', without end: hold it in a list, or make it an ordinary class


@value_type
@dataclass
class Back:
    a: There  # ERR the @value_type 'Back' holds itself by value through 'a', without end: hold it in a list, or make it an ordinary class


@value_type
class Unhashed:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a


@value_type
@dataclass(frozen=True)
class Partly:
    a: Unhashed = field(hash=False)
    b: int = 0


@value_type
@dataclass(frozen=True)
class Wholly:
    a: Unhashed
    b: int = 0


kept: Frozen = Frozen(1)
module_level: list[int] = [1 for kept.a in [1]]  # ERR cannot assign to field 'a': 'Frozen' is a frozen dataclass; build a changed copy with dataclasses.replace(...)  # ERR unsupported comprehension target: expected a name or a tuple/list of targets (control-flow.md §1b)
in_a_comprehension: list[int] = [BaseException for BaseException in [1]]


def reads_an_underscore(a: int = _) -> int:  # ERR name '_' is not defined
    return a


def hashed(p: Partly, w: Wholly, e: Endless) -> None:
    d = {e}
    a = {p}
    b = {w}  # ERR 'Unhashed' cannot be hashed as a set member: a @value_type has no identity to hash by, so it needs a '__hash__' of its own or the
    c = {w: 1}  # ERR 'Unhashed' cannot be hashed as a dict key: a @value_type has no identity to hash by, so it needs a '__hash__' of its own or the


def places_of_rows(r: Row, s: Segment) -> None:
    r[0].x = 1  # ERR cannot assign to field 'x' of a copy: 'Point' is a @value_type, and this expression hands one out by value; assign it to a
    r.segment().a.x = 1  # ERR cannot assign to field 'x' of a copy: 'Point' is a @value_type, and this expression hands one out by value; assign it to a


def places(
    o: Owner, s: Segment, xs: list[Point], m: dict[str, Point], t: tuple[Point, int], v: vector[Point], u: tuple[Point, ...],
    d: OrderedDict[str, Point], z: Sequence[Point], f: Frozen
) -> None:
    o.p.x = 1
    o.s.a.x = 1
    s.a.x = 1
    xs[0].x = 1
    xs[0].y += 1
    m["a"].x = 1
    v[0].x = 1
    o.q.x = 1  # ERR cannot assign to field 'x' of a copy: 'Point' is a @value_type, and this expression hands one out by value; assign it to a
    o.get().x = 1  # ERR cannot assign to field 'x' of a copy: 'Point' is a @value_type, and this expression hands one out by value; assign it to a
    Point(1).x = 1  # ERR cannot assign to field 'x' of a copy: 'Point' is a @value_type, and this expression hands one out by value; assign it to a
    t[0].x = 1
    u[0].x = 1  # ERR cannot assign to field 'x' of a copy: 'Point' is a @value_type, and this expression hands one out by value; assign it to a
    d["a"].x = 1  # ERR cannot assign to field 'x' of a copy: 'Point' is a @value_type, and this expression hands one out by value; assign it to a
    z[0].x = 1  # ERR cannot assign to field 'x' of a copy: 'Point' is a @value_type, and this expression hands one out by value; assign it to a
    f.a = 1  # ERR cannot assign to field 'a': 'Frozen' is a frozen dataclass; build a changed copy with dataclasses.replace(...)
    missing.p.x = 1  # ERR name 'missing' is not defined
    (xs[0] if xs else s.a).x = 1  # ERR cannot assign to field 'x' of a copy: 'Point' is a @value_type, and this expression hands one out by value; assign it to a


def builtins_natpy_has_not() -> None:
    a = eval  # ERR 'eval' is not supported by NatPy: there is no runtime compiler
    b = eval("1")  # ERR 'eval' is not supported by NatPy: there is no runtime compiler
    c = NotImplemented  # ERR 'NotImplemented' is not supported by NatPy: operator dunders dispatch statically, so one cannot defer to the other operand by
    d = _  # ERR name '_' is not defined
    e = undefined_name  # ERR name 'undefined_name' is not defined


def own_eval(eval: Callable[[str], int]) -> int:
    f = lambda NotImplemented: NotImplemented
    return eval("1")


def constants() -> None:
    a: int = ...  # ERR incompatible type: 'str' is not assignable to 'int'
    c: int = 99999999999999999999  # ERR integer literal 99999999999999999999 does not fit a 64-bit 'int'; only a 'cython.libc.stdint.uint64_t' (or another unsigned
    d: str = b"a"  # ERR incompatible type: 'bytes' is not assignable to 'str'


def __main__() -> int:
    return 0
