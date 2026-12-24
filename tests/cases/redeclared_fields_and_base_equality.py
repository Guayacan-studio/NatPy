# natpy-test: kind=case expect=run
# summary: a subclass that gives a field of its base another starting value shares the base's storage, whatever the
#   base is (plain, abstract, a Protocol, generic, a dataclass); == against an abstract base; an overloaded __setitem__
#   picked by its value; a local that stays not None through a loop
# exercises: 01-type-system/classes-inheritance.md, 03-semantics/operators-dunders.md, 01-type-system/nullability.md
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Protocol

from test_registry import ITestRegistry


@dataclass
class Point:
    a: int = 1
    b: str = "x"

    def bump(self) -> int:
        self.a += 1
        return self.a


@dataclass
class Far(Point):
    a: int = 5


@dataclass
class Farther(Far):
    c: int = 0
    b: str = "r"


class Base:
    name: str = "base"
    n: int = 1

    def show(self) -> str:
        return self.name


class Sub(Base):
    n: int = 2
    m: int = 3
    name = "sub"


class SubSub(Sub):
    name: str

    def __init__(self) -> None:
        self.name = "subsub"


class Shape(ABC):
    kind: str

    @abstractmethod
    def area(self) -> int: ...

    def show(self) -> str:
        return f"{self.kind} {self.area()}"


class Square(Shape):
    kind = "square"

    def area(self) -> int:
        return 4


@dataclass
class Num(Shape):
    v: int
    kind: str = "num"

    def area(self) -> int:
        return self.v


class Named(Protocol):
    name: str


class Impl(Named):
    name: str = "impl"


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


class IntBox(Box[int]):
    v: int


def label[T: Named](x: T) -> str:
    return x.name


def test_one_storage() -> None:
    q = Far()
    p: Point = q
    assert p.bump() == 6 and q.a == 6 and Far(7).bump() == 8
    assert Farther(1, "z", 3).b == "z" and Farther().b == "r" and Farther().a == 5
    a = Sub()
    b: Base = a
    assert b.show() == "sub" and b.n == 2
    b.name = "changed"
    assert a.name == "changed" and Sub().name == "sub" and SubSub().show() == "subsub"
    assert Square().show() == "square 4" and Num(3).show() == "num 3" and label(Impl()) == "impl" and IntBox(3).v == 3


def equals(a: Shape, b: Shape | None) -> bool:
    return a == b


def test_equality_at_an_abstract_base() -> None:
    s = Square()
    shape: Shape = Num(0)
    assert shape == Num(0) and shape != Num(1)
    assert equals(s, s) and not equals(s, Square()) and equals(Num(3), Num(3)) and not equals(s, None)
    shapes: list[Shape] = [Num(1), s]
    assert Num(1) in shapes and Num(5) not in shapes and shapes.index(s) == 1


class Table:
    d: dict[str, str]

    def __init__(self) -> None:
        self.d = {}

    def __setitem__(self, k: str | int, v: str | int) -> None:
        self.d[str(k)] = str(v)

    def __getitem__(self, k: str | int) -> str:
        return self.d[str(k)]


def test_setitem_overloads() -> None:
    t = Table()
    t["a"] = "x"
    t["b"] = 3
    t[1] = 4
    assert t["a"] == "x" and t["b"] == "3" and t[1] == "4"


def total(start: int | None, n: int) -> int:
    if start is None:
        start = 3
    while n > 0:
        start += n
        n -= 1
    for i in range(2):
        start = start + i
    return start


def test_not_none_through_a_loop() -> None:
    assert total(None, 2) == 7 and total(1, 0) == 2


def twice(x: int) -> int:
    return x * 2


def test_functions_as_values() -> None:
    g: Callable[[int], int] = twice
    assert twice == g and g == twice

    def work(k: int, times: int = 3) -> int:
        return k * times

    assert partial(work, 2, times=4)() == 8 and work(2, times=5) == 10


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_one_storage, test_one_storage.__name__)
    registry.add_test_method(test_equality_at_an_abstract_base, test_equality_at_an_abstract_base.__name__)
    registry.add_test_method(test_setitem_overloads, test_setitem_overloads.__name__)
    registry.add_test_method(test_not_none_through_a_loop, test_not_none_through_a_loop.__name__)
    registry.add_test_method(test_functions_as_values, test_functions_as_values.__name__)
