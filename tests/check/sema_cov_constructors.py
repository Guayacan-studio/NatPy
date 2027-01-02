# Constructions of every kind of class, and calls of subscripted names: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import array as am
import cython
import collections
from abc import ABC, abstractmethod
from collections import OrderedDict
from enum import Enum, IntEnum, StrEnum
from typing import Callable
from cython import double as cdouble, sizeof
from cython.libcpp import vector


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


class Color(Enum):
    RED = 1
    GREEN = 2


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Mode(StrEnum):
    A = "a"


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v

    @classmethod
    def make(cls, v: T) -> Box[T]:
        return cls(v)

    @staticmethod
    def zero() -> int:
        return 0

    def conv[U](self, u: U) -> U:
        return u


def fn(a: int, b: str = "x") -> int:
    return a


gt: type[C] = C
gx: list[type[C]] = [C]


class AE(Exception, ABC):
    @abstractmethod
    def m(self) -> int: ...
class AP(ABC):
    @property
    @abstractmethod
    def p(self) -> int: ...
class AQ(AP):
    @property
    def p(self) -> int:
        return 1


class Mix:
    def m(self) -> int:
        return 1


class Mx(Enum):
    A = 1
    B = "b"


def abstract_enum_and_builtin_classes() -> None:
    AQ()
    Mix()
    Color(1)
    Mode("a")
    Level(1)


def subscripted_callees(xs: list[int], t: tuple[int, ...]) -> None:
    b = list[int](xs)
    e2 = Box[int](1)
    g = Box(1)
    h: Box[float] = Box(1)
    i: Box[Callable[[int], int]] = Box(lambda q: q)
    k: Box[list[float]] = Box([1])
    l = am.array[int]("i")
    m = collections.OrderedDict[str, int]()
    n = collections.OrderedDict[str, int]([("a", 1)])
    p = vector[cython.int]()


def constructors_in_a_generic[T](x: T, xs: list[T], t: list[tuple[T, T]]) -> None:
    a = Box(x)
    b = list(xs)
    c = dict(t)
    d = set(xs)


def class_values(ts: list[type[C]], c: C) -> None:
    ts[0].make()
    ts[0].s(1)
    gx[0].make()
    Box[int].make(1)
    Box[int].zero()
    Box.zero()
    gt.make()


def abstract_enum_and_builtin_classes_rejected() -> None:
    AE("a")  # ERR cannot instantiate abstract class 'AE': it does not implement the abstract method 'm'
    AP()  # ERR cannot instantiate abstract class 'AP': it does not implement the abstract method 'p'
    Mix(1)  # ERR 'Mix()' takes no arguments: neither 'Mix' nor any base class declares '__init__' (and it is not a @dataclass), so it is constructed as 'Mix()'
    Mix(x=1)  # ERR 'Mix()' takes no arguments: neither 'Mix' nor any base class declares '__init__' (and it is not a @dataclass), so it is constructed as 'Mix()'
    Mx(1)  # ERR 'Mx(...)' cannot look a member up by its value, as its values have different types; 'Mx["NAME"]' finds one by its name
    Mx("b")  # ERR 'Mx(...)' cannot look a member up by its value, as its values have different types; 'Mx["NAME"]' finds one by its name
    Color("a")  # ERR 'Color(...)' takes one 'int', the value of a member; 'Color["NAME"]' finds one by its name
    Color(k=1)  # ERR 'Color(...)' takes one 'int', the value of a member; 'Color["NAME"]' finds one by its name
    Color(fn)  # ERR 'Color(...)' takes one 'int', the value of a member; 'Color["NAME"]' finds one by its name
    Color(1, 2)  # ERR 'Color(...)' takes one 'int', the value of a member; 'Color["NAME"]' finds one by its name
    Color(*[1])  # ERR 'Color(...)' takes one 'int', the value of a member; 'Color["NAME"]' finds one by its name
    property(fn)  # ERR property(...) constructor syntax is not supported; use the @property decorator
    object(1)  # ERR 'object()' with 1 positional argument is not supported by NatPy
    type(1, 2)  # ERR 'type()' with 2 positional arguments is not supported by NatPy
    str(1, 2)  # ERR str() takes one argument; decode bytes with 'data.decode()'


def subscripted_callees_rejected(xs: list[int], t: tuple[int, ...]) -> None:
    a = list[int](*xs)  # ERR cannot spread '*' argument into '__init__': only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time -- a fixed tuple can be spread once it has a name
    c = list[int](1)  # ERR 'int' object is not iterable
    d = list[missing](1)  # ERR unresolved type name 'missing'  # ERR 'int' object is not iterable
    e = Box[missing](1)  # ERR unresolved type name 'missing'
    e3 = Box[int, str](1)  # ERR 'Box[...]' expects 1 type argument(s), got 2
    j: Box[Callable[[int], int]] = Box("a")  # ERR cannot convert 'Box[str]' to 'Box[Callable[[int], int]]': type parameter 'T' of 'Box' is invariant: 'str' does not exactly match 'Callable[[int], int]'
    o = vector[missing]()  # ERR unresolved type name 'missing'
    q = missing[0](1)  # ERR name 'missing' is not defined
    r = C[int](1)  # ERR 'C' takes no type arguments
    s = am.nope[int](1)  # ERR unresolved type 'nope' in module 'array'
    u = cython.int[0](1)  # ERR a literal cannot be used as a type expression  # ERR 'cython.int' takes no type arguments
    v = missing.foo[0](1)  # ERR name 'missing' is not defined
    w = xs.foo[0](1)  # ERR 'list[int]' object has no attribute 'foo'  # ERR cannot call a value of no known type: annotate the variable or the display it comes from
    x = C(1).x[0](1)  # ERR 'int' object is not subscriptable  # ERR cannot call a value of no known type: annotate the variable or the display it comes from
    y = cdouble[0](1)  # ERR a literal cannot be used as a type expression  # ERR 'cdouble' takes no type arguments
    z = sizeof[0](1)  # ERR cython.sizeof cannot be subscripted; write cython.sizeof(T)


class Packs[T]:
    @staticmethod
    def count(*xs: T) -> int:
        return len(xs)

    @staticmethod
    def total(*xs: list[T]) -> int:
        return len(xs)


def class_values_rejected(ts: list[type[C]], c: C) -> None:
    ts[0].m(c)  # ERR 'C.m' is an instance method: call it on an instance
    missing[0].make()  # ERR name 'missing' is not defined
    Box[int].get()  # ERR 'Box[int].get' is an instance method: call it on an instance
    Box[int].nope()  # ERR type object 'Box[int]' has no attribute 'nope'
    Box.make(1)  # ERR 'Box.make' depends on the type parameters of 'Box': name them in the call ('Box[...].make(...)')
    Packs.count(1)  # ERR 'Packs.count' depends on the type parameters of 'Packs': name them in the call ('Packs[...].count(...)')
    Packs.total()  # ERR 'Packs.total' depends on the type parameters of 'Packs': name them in the call ('Packs[...].total(...)')
    gt()  # ERR cannot call the class value 'gt': NatPy constructs a class by its name ('C(...)'), not through a 'type' value


def __main__() -> int:
    return 0
