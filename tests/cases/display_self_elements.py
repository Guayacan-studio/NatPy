# natpy-test: kind=case expect=run
# summary: a bare `self` stored as a value -- an element of a list/set/tuple display, a dict display
#   key and value, a nested display, a `*` unpacking display, a comprehension element, a ternary /
#   `or` arm, a lambda result, an `object` slot, an `in` needle -- is adopted into a real Ref<T>
#   handle (reference class) or dereferenced (@value_type), never stored as the raw `this` pointer.
# exercises: 01-type-system/memory-model.md, 02-runtime-library/collections.md
from __future__ import annotations
from dataclasses import dataclass
from typing import Callable, Iterable
from natpy import value_type
from test_registry import ITestRegistry


class Node:
    name: str
    children: list[Node]

    def __init__(self, name: str) -> None:
        self.name = name
        self.children = []

    def as_list(self) -> list[Node]:
        return [self]

    def as_local_queue(self) -> int:
        queue: list[Node] = [self]
        seen = 0
        while queue:
            node = queue.pop()
            seen += 1
            queue.extend(node.children)

        return seen

    def as_tuple(self) -> tuple[Node, int]:
        return (self, len(self.name))

    def as_set(self) -> set[Node]:
        return {self}

    def as_dict_key(self) -> dict[Node, int]:
        return {self: 1}

    def as_dict_value(self) -> dict[str, Node]:
        return {self.name: self}

    def nested(self) -> list[list[Node]]:
        return [[self], [self, self]]

    def with_children(self) -> list[Node]:
        return [self, *self.children]

    def comprehension(self) -> list[Node]:
        return [self for _ in range(2)]

    def keyed(self) -> dict[str, Node]:
        return {n.name: self for n in self.children}

    def pick(self, other: Node | None) -> Node:
        return other if other is not None else self

    def fallback(self, other: Node | None) -> Node:
        return other or self

    def getter(self) -> Callable[[], Node]:
        return lambda: self

    def boxed(self) -> list[object]:
        return [self, 1]

    def is_listed(self, others: list[Node]) -> bool:
        return self in [*others, self]

    def is_in_pair(self, other: Node) -> bool:
        return self in (other, self)

    def count_self_and(self, others: Iterable[Node]) -> int:
        return len([self, *others])


@value_type
@dataclass(frozen=True)
class Point:
    x: int
    y: int

    def pair_list(self) -> list[Point]:
        return [self, Point(0, 0)]

    def pair_tuple(self) -> tuple[Point, int]:
        return (self, self.x)

    def keyed(self) -> dict[str, Point]:
        return {"p": self}

    def mirrored(self) -> list[Point]:
        return [Point(self.y, self.x), *[self]]


def test_self_in_reference_class_displays() -> None:
    a = Node("a")
    b = Node("b")
    a.children = [b]
    assert a.as_list()[0] is a
    assert a.as_local_queue() == 2
    t = a.as_tuple()
    assert t[0] is a and t[1] == 1
    assert a in a.as_set()
    assert a.as_dict_key()[a] == 1
    assert a.as_dict_value()["a"] is a
    assert a.nested()[1][1] is a
    both = a.with_children()
    assert len(both) == 2 and both[0] is a and both[1] is b
    assert a.boxed()[0] is a
    assert a.count_self_and([b, b]) == 3


def test_self_in_comprehensions_and_arms() -> None:
    a = Node("a")
    b = Node("b")
    a.children = [b]
    comp = a.comprehension()
    assert len(comp) == 2 and comp[1] is a
    assert a.keyed()["b"] is a
    assert a.pick(None) is a
    assert a.pick(b) is b
    assert a.fallback(None) is a
    assert a.getter()() is a


def test_self_as_membership_needle() -> None:
    a = Node("a")
    b = Node("b")
    assert a.is_listed([b])
    assert a.is_in_pair(b)


def test_value_type_self_in_displays() -> None:
    p = Point(1, 2)
    assert p.pair_list() == [Point(1, 2), Point(0, 0)]
    assert p.pair_tuple() == (Point(1, 2), 1)
    assert p.keyed()["p"] == Point(1, 2)
    assert p.mirrored() == [Point(2, 1), Point(1, 2)]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_self_in_reference_class_displays, test_self_in_reference_class_displays.__name__)
    registry.add_test_method(test_self_in_comprehensions_and_arms, test_self_in_comprehensions_and_arms.__name__)
    registry.add_test_method(test_self_as_membership_needle, test_self_as_membership_needle.__name__)
    registry.add_test_method(test_value_type_self_in_displays, test_value_type_self_in_displays.__name__)
