# Calls of a property descriptor and its functions: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type


class C:
    x: int

    def __init__(self, x: int = 0) -> None:
        self.x = x

    def m(self, a: int = 1) -> int:
        return a

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


class D(C):
    pass


@value_type
@dataclass
class V:
    a: int


class Desc:
    _v: int

    @property
    def v(self) -> int:
        return 1

    @v.setter
    def v(self, x: int) -> None:
        pass


class Desc2(Desc):
    pass


class GD[T]:
    t: T

    def __init__(self, t: T) -> None:
        self.t = t

    @property
    def v(self) -> T:
        return self.t

    @v.setter
    def v(self, x: T) -> None:
        pass


def descriptor_calls(a: Desc, o: object, b: GD[int], a2: Desc2) -> None:
    type(a).v.fget(a)
    type(a).v.fset(a, 1)
    type(a).v.fset(a2, True)
    type(a).v.__get__(a)
    type(a).v.__set__(a, 1.5)
    type(a).v.__set__(a, "a")
    type(a).v.__set__(o, o)
    type(a).v.__set__(a2, True)
    Desc.v.__set__(a2, V(1))
    GD[int].v.__set__(b, 1)
    GD[int].v.__set__(b, "a")
    GD[int].v.__set__(GD("a"), 1)
    GD[C].v.__set__(GD(C(1)), D(1))


def descriptor_calls_in_a_generic[T](x: GD[T], y: T, z: Desc) -> None:
    type(x).v.__set__(x, y)
    type(x).v.__set__(x, 1)
    Desc.v.__set__(z, y)
    GD[T].v.__set__(x, y)
    GD[list[T]].v.__set__(GD([y]), [y])
    GD[int].v.__set__(GD(1), [y])


def descriptor_calls_rejected(a: Desc, o: object, b: GD[int], a2: Desc2) -> None:
    type(a).v.fset(a, 1.5)  # ERR incompatible type: 'float' is not assignable to 'int'
    type(a).v.fset(a, "a")  # ERR incompatible type: 'str' is not assignable to 'int'
    type(a).v.fset(a, missing)  # ERR name 'missing' is not defined
    type(a).v.fset(o, o)  # ERR incompatible type: 'object' is not assignable to 'Desc'  # ERR incompatible type: 'object' is not assignable to 'int'
    type(a).v.__set__(a2, None)  # ERR cannot assign None to a value of type 'object': its type is not nullable here (write 'object | None' on the target to allow None)
    Desc.v.__set__(C(1), missing)  # ERR name 'missing' is not defined


def __main__() -> int:
    return 0
