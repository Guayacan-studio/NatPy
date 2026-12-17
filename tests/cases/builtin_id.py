# natpy-test: kind=case expect=run
# summary: `id(obj)` is an int that is equal for the same live object (through any alias, base class or `object` handle) and different for different live objects, so it works as a dictionary key; `id(None)` is one fixed value
# exercises: 05-stdlib/builtins.md, 05-stdlib/scope-triage.md

from __future__ import annotations
from test_registry import ITestRegistry


class Thing:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def my_id(self) -> int:
        return id(self)


class Base:
    pass


class Derived(Base):
    pass


def test_same_object_same_id() -> None:
    a = Thing("a")
    b = Thing("b")
    alias = a
    assert id(a) == id(a)
    assert id(a) == id(alias)
    assert id(a) != id(b)
    assert a.my_id() == id(a)


def test_id_through_base_and_object_handles() -> None:
    d = Derived()
    as_base: Base = d
    as_object: object = d
    assert id(d) == id(as_base)
    assert id(d) == id(as_object)
    assert id(Derived()) != id(d)


def test_id_of_containers_and_strings() -> None:
    items: list[int] = [1, 2]
    other: list[int] = [1, 2]
    table: dict[str, int] = {"k": 1}
    text = "x" * 40
    assert id(items) == id(items)
    assert id(items) != id(other)
    assert id(table) == id(table)
    same_text = text
    assert id(text) == id(same_text)


def test_id_as_dictionary_key() -> None:
    things = [Thing("one"), Thing("two"), Thing("three")]
    by_id: dict[int, str] = {}
    for t in things:
        by_id[id(t)] = t.name
    assert len(by_id) == 3
    assert by_id[id(things[1])] == "two"
    seen: set[int] = set()
    for t in things:
        seen.add(id(t))
        seen.add(id(t))
    assert len(seen) == 3


def maybe(t: Thing | None) -> int:
    return id(t)


def test_id_of_none_and_nullable() -> None:
    t = Thing("t")
    assert maybe(None) == maybe(None)
    assert maybe(None) != maybe(t)
    assert maybe(t) == id(t)
    assert maybe(t) != 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_same_object_same_id, test_same_object_same_id.__name__)
    registry.add_test_method(test_id_through_base_and_object_handles, test_id_through_base_and_object_handles.__name__)
    registry.add_test_method(test_id_of_containers_and_strings, test_id_of_containers_and_strings.__name__)
    registry.add_test_method(test_id_as_dictionary_key, test_id_as_dictionary_key.__name__)
    registry.add_test_method(test_id_of_none_and_nullable, test_id_of_none_and_nullable.__name__)
