# natpy-test: kind=case expect=run
# summary: a class body that gives a method another name (`__rmul__ = __mul__`, `length = size`): dunders, properties
#   with their setter, static methods, aliases of aliases, a subclass overriding only the original, value and generic
#   classes
# exercises: 01-type-system/classes-inheritance.md §4d

from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type

from test_registry import ITestRegistry


class M:
    __slots__ = ("v",)
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def __mul__(self, k: int) -> M:
        return M(self.v * k)

    __rmul__ = __mul__

    def size(self) -> int:
        return self.v

    length = size
    count = total = length

    @property
    def half(self) -> int:
        return self.v // 2

    @half.setter
    def half(self, x: int) -> None:
        self.v = x * 2

    mid = half

    @staticmethod
    def make(v: int) -> M:
        return M(v)

    build = make

    def __repr__(self) -> str:
        return f"M({self.v})"

    __str__ = __repr__


class N(M):
    def size(self) -> int:
        return -1


@value_type
@dataclass
class V:
    x: int

    def __add__(self, o: int) -> V:
        return V(self.x + o)

    __radd__ = __add__


class Box[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item

    def get(self) -> T:
        return self.item

    fetch = get


def test_reflected_operator() -> None:
    m = M(3)
    assert (m * 2).v == 6
    assert (2 * m).v == 6
    assert (2 + V(1)).x == 3


def test_methods() -> None:
    m = M(3)
    assert m.length() == 3
    assert m.count() == 3
    assert m.total() == 3
    assert M.build(4).v == 4
    assert str(m) == "M(3)"
    assert Box("a").fetch() == "a"


def test_property() -> None:
    m = M(3)
    assert m.mid == 1
    m.mid = 10
    assert m.v == 20


def test_override_leaves_the_alias() -> None:
    n = N(5)
    assert n.size() == -1
    assert n.length() == 5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_reflected_operator, test_reflected_operator.__name__)
    registry.add_test_method(test_methods, test_methods.__name__)
    registry.add_test_method(test_property, test_property.__name__)
    registry.add_test_method(test_override_leaves_the_alias, test_override_leaves_the_alias.__name__)
