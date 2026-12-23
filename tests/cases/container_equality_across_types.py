# natpy-test: kind=case expect=run
# summary: containers of different element types compare by value, element by element
from __future__ import annotations

from collections import OrderedDict

from test_registry import ITestRegistry


class Animal:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __lt__(self, other: Animal) -> bool:
        return self.n < other.n


class Cat(Animal):
    pass


def test_lists() -> None:
    ints: list[int] = [1, 2]
    floats: list[float] = [1.0, 2.5]
    maybe: list[int | None] = [1, None]
    anything: list[object | None] = [1, None]
    flags: list[bool] = [True]
    assert ints != floats and ints < floats and floats > ints
    assert maybe == anything and anything == maybe
    assert [1] == flags and flags <= ints

    names: list[str] = ["a"]
    objects: list[object] = ["a"]
    assert objects == names and names == objects
    assert objects == ["a"] and ["a"] == objects and objects != ["a", "b"] and objects != [1]

    cat: Cat = Cat(1)
    animals: list[Animal] = [cat]
    cats: list[Cat] = [cat]
    assert animals == cats and cats == animals and animals == [cat] and animals != [Cat(1)]
    assert cats < [Animal(2)]

    nested: list[list[object]] = [["a", 1]]
    names_nested: list[list[str]] = [["a", "b"]]
    assert nested != names_nested
    rows: list[tuple[int, str]] = [(1, "a")]
    wide_rows: list[tuple[float, object]] = [(1.0, "a")]
    assert rows == wide_rows


def test_dicts() -> None:
    ints: dict[str, int] = {"a": 1}
    floats: dict[str, float] = {"a": 1.0}
    by_object: dict[object, int] = {"a": 1}
    maybe: dict[str, int | None] = {"a": 1}
    values: dict[str, object] = {"a": 1}
    assert ints == floats and ints == by_object and by_object == ints and ints == maybe
    assert values == {"a": 1} and values != {"a": "b"} and values == ints
    lists: dict[str, list[int]] = {"a": [1]}
    float_lists: dict[str, list[float]] = {"a": [1.0]}
    assert lists == float_lists
    int_keys: dict[int, str] = {1: "x"}
    float_keys: dict[float, str] = {1.0: "x"}
    assert int_keys == float_keys and float_keys == int_keys


def test_ordered_dicts() -> None:
    first: OrderedDict[str, int] = OrderedDict()
    second: OrderedDict[str, float] = OrderedDict()
    first["a"] = 1
    first["b"] = 2
    second["b"] = 2.0
    second["a"] = 1.0
    assert first != second
    plain: dict[str, int] = {"b": 2, "a": 1}
    wide: dict[str, float] = {"b": 2.0, "a": 1.0}
    assert first == plain and plain == first and first == wide


def test_sets() -> None:
    ints: set[int] = {1, 2}
    floats: set[float] = {1.0, 2.0}
    more: set[float] = {1.0, 2.0, 3.0}
    objects: set[object] = {1, 2}
    names: set[str] = {"a"}
    frozen: frozenset[int] = frozenset([1, 2])
    assert ints == floats and ints == objects and objects == ints and frozen == floats
    assert ints != names and ints < more and more >= ints and not (ints < floats) and ints <= objects


def test_tuples() -> None:
    ints: tuple[int, ...] = (1, 2)
    floats: tuple[float, ...] = (1.0, 2.5)
    assert ints != floats and ints < floats
    assert (1, [1]) == (1.0, [1.0]) and (1, [1]) < (1.0, [1.5])


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_lists, test_lists.__name__)
    registry.add_test_method(test_dicts, test_dicts.__name__)
    registry.add_test_method(test_ordered_dicts, test_ordered_dicts.__name__)
    registry.add_test_method(test_sets, test_sets.__name__)
    registry.add_test_method(test_tuples, test_tuples.__name__)
