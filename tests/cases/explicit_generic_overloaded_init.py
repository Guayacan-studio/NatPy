# natpy-test: kind=case expect=run
# summary: an explicitly subscripted constructor of a generic class whose __init__ is union-expanded -- array[float]('d', [1, 2]), array[int](...) and a user generic with an overloaded __init__
# exercises: 01-type-system/generics.md, 01-type-system/unions.md, 05-stdlib/scope-triage.md

from __future__ import annotations

from array import array
from test_registry import ITestRegistry


class Bag[T]:
    items: list[T]
    count: int

    def __init__(self, first: T, repeat: int | str = "abc") -> None:
        self.items = []
        if isinstance(repeat, int):
            self.count = repeat
        else:
            self.count = len(repeat)
        for _ in range(self.count):
            self.items.append(first)


def test_array_explicit_subscript() -> None:
    f = array[float]("d", [1, 2])
    assert f.tolist() == [1.0, 2.0] and f.itemsize == 8
    g = array[float]("f")
    g.append(2.5)
    assert g.tolist() == [2.5]
    i = array[int]("i", [1, 2, 3])
    assert i.tolist() == [1, 2, 3] and i.itemsize == 4
    j = array[int]("B", b"\x01\x02")
    assert j.tolist() == [1, 2]
    k = array[int]("h", range(3))
    assert k.tolist() == [0, 1, 2]
    empty = array[int]("q")
    assert len(empty) == 0


def test_user_generic_overloaded_init() -> None:
    a = Bag[int](7)
    assert a.items == [7, 7, 7] and a.count == 3
    b = Bag[str]("x", 2)
    assert b.items == ["x", "x"]
    c = Bag[int](1, "ab")
    assert c.items == [1, 1] and c.count == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_array_explicit_subscript, test_array_explicit_subscript.__name__)
    registry.add_test_method(test_user_generic_overloaded_init, test_user_generic_overloaded_init.__name__)
