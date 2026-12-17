# natpy-test: kind=case expect=run
# summary: `self` used as a first-class value inside __init__ (passed to another object's constructor, to a free function, or appended to a container) stays a live, correctly-tracked object on both memory-model backends
# exercises: 02-type-system/memory-model.md, 03-semantics/classes.md

from __future__ import annotations
from test_registry import ITestRegistry


class Group:
    owner: Node

    def __init__(self, owner: Node) -> None:
        self.owner = owner


class Registry:
    members: list[Node]

    def __init__(self) -> None:
        self.members = []

    def register(self, n: Node) -> None:
        self.members.append(n)


def name_of(n: Node) -> str:
    return n.name


class Node:
    name: str
    children: Group
    label: str

    def __init__(self, name: str) -> None:
        self.name = name
        self.children = Group(owner=self)
        self.label = name_of(self)


class Registered:
    name: str

    def __init__(self, name: str, registry: Registry) -> None:
        self.name = name
        registry.register(Node(name))


def test_self_into_nested_constructor() -> None:
    n: Node = Node("root")
    assert n.children.owner.name == "root"
    assert n.children.owner is n


def test_self_into_free_function() -> None:
    n: Node = Node("leaf")
    assert n.label == "leaf"


def test_self_into_container_of_another_object() -> None:
    r: Registry = Registry()
    _ = Registered("a", r)
    _ = Registered("b", r)
    assert len(r.members) == 2
    assert r.members[0].name == "a"
    assert r.members[1].children.owner.name == "b"


def test_self_reference_survives_allocation_pressure() -> None:
    kept: list[Node] = []
    i: int = 0
    while i < 20000:
        n: Node = Node("n")
        if i % 2000 == 0:
            kept.append(n)
        i = i + 1
    assert len(kept) == 10
    j: int = 0
    while j < len(kept):
        assert kept[j].children.owner is kept[j]
        assert kept[j].children.owner.name == "n"
        assert kept[j].label == "n"
        j = j + 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_self_into_nested_constructor, test_self_into_nested_constructor.__name__)
    registry.add_test_method(test_self_into_free_function, test_self_into_free_function.__name__)
    registry.add_test_method(test_self_into_container_of_another_object, test_self_into_container_of_another_object.__name__)
    registry.add_test_method(test_self_reference_survives_allocation_pressure, test_self_reference_survives_allocation_pressure.__name__)
