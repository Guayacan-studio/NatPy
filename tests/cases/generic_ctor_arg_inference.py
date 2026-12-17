# natpy-test: kind=case expect=run
# summary: a bare generic-class constructor call (no explicit type arguments) binds the class's type
#   parameters from its arguments like a generic function call -- a generic dataclass, a plain generic
#   class, inside a generic method where the enclosing type parameter has the same or a different name,
#   an empty `[]` argument next to one that binds T, an inherited generic `__init__`, and two type
#   parameters bound by different arguments
# exercises: 01-type-system/generics.md
from __future__ import annotations

from dataclasses import dataclass

from test_registry import ITestRegistry


@dataclass(frozen=True)
class Changed[T]:
    a: int
    new_items: list[T]
    old_items: list[T]


class Plain[T]:
    first: int
    items: list[T]
    more: list[T]

    def __init__(self, first: int, items: list[T], more: list[T]) -> None:
        self.first = first
        self.items = items
        self.more = more


class SubPlain[T](Plain[T]):
    pass


@dataclass(frozen=True)
class Pair[K, V]:
    key: K
    value: V


class SameName[T]:
    data: list[T]
    last: Changed[T] | None

    def __init__(self, items: list[T]) -> None:
        self.data = list(items)
        self.last = None

    def __len__(self) -> int:
        return len(self.data)

    def clear_all(self) -> int:
        items: list[T] = self.data.copy()
        self.data.clear()
        self.report(Changed(0, [], items))
        return len(items)

    def report(self, c: Changed[T]) -> None:
        self.last = c


class OtherName[U]:
    data: list[U]
    last: Changed[U] | None

    def __init__(self, items: list[U]) -> None:
        self.data = list(items)
        self.last = None

    def __len__(self) -> int:
        return len(self.data)

    def clear_all(self) -> int:
        items: list[U] = self.data.copy()
        self.data.clear()
        self.report(Changed(1, items, []))
        return len(items)

    def report(self, c: Changed[U]) -> None:
        self.last = c


def test_concrete_dataclass_ctor() -> None:
    c = Changed(3, [1], [2, 3])
    assert c.a == 3
    assert c.new_items == [1]
    assert c.old_items[1] == 3
    e = Changed(0, [], ["x"])
    assert len(e.new_items) == 0
    assert e.old_items == ["x"]


def test_plain_generic_ctor() -> None:
    p = Plain(0, [], [1.5])
    assert len(p.items) == 0
    assert p.more[0] == 1.5
    s = SubPlain(2, ["a"], [])
    assert s.items == ["a"]
    assert s.first == 2


def test_same_name_enclosing_type_param() -> None:
    x = SameName[int]([1, 2])
    assert x.clear_all() == 2
    assert len(x) == 0
    last = x.last
    assert last is not None
    assert last.old_items == [1, 2]
    assert len(last.new_items) == 0


def test_other_name_enclosing_type_param() -> None:
    x = OtherName[str](["p"])
    assert x.clear_all() == 1
    last = x.last
    assert last is not None
    assert last.a == 1
    assert last.new_items == ["p"]


def test_two_type_params() -> None:
    p = Pair("k", 4)
    assert p.key == "k"
    assert p.value + 1 == 5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_concrete_dataclass_ctor, test_concrete_dataclass_ctor.__name__)
    registry.add_test_method(test_plain_generic_ctor, test_plain_generic_ctor.__name__)
    registry.add_test_method(test_same_name_enclosing_type_param, test_same_name_enclosing_type_param.__name__)
    registry.add_test_method(test_other_name_enclosing_type_param, test_other_name_enclosing_type_param.__name__)
    registry.add_test_method(test_two_type_params, test_two_type_params.__name__)
