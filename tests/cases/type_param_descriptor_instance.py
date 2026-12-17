# natpy-test: kind=native-only expect=run
# summary: a `type[T]` parameter binds `T` to the class's *instances* everywhere in the signature and
#   body (`list[T]`, `T | None`, `cast(T, x)`), for a free function and a method; `isinstance(x, t)`
#   against the parameter still works; a generic class's class object binds `T` too (as an argument and
#   forwarded). kind=native-only because the differential oracle's checked `cast` cannot test against a type
#   parameter (`isinstance(x, T)` is a TypeError there), nor `isinstance` against `Box[int]`.
# exercises: docs/01-type-system/generics.md (type[T] parameters), docs/01-type-system/classes-inheritance.md (type[C])

from __future__ import annotations

from typing import cast


class type_param_descriptor__Node:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


class type_param_descriptor__Leaf(type_param_descriptor__Node):
    weight: int

    def __init__(self, name: str, weight: int) -> None:
        super().__init__(name)
        self.weight = weight


class type_param_descriptor__Branch(type_param_descriptor__Node):
    pass


def type_param_descriptor__find_all[T: type_param_descriptor__Node](nodes: list[type_param_descriptor__Node], node_type: type[T]) -> list[T]:
    found: list[T] = []
    for node in nodes:
        if isinstance(node, node_type):
            found.append(cast(T, node))

    return found


def type_param_descriptor__find_first[T: type_param_descriptor__Node](nodes: list[type_param_descriptor__Node], node_type: type[T]) -> T | None:
    for node in nodes:
        if isinstance(node, node_type):
            return cast(T, node)

    return None


class type_param_descriptor__Tree:
    nodes: list[type_param_descriptor__Node]

    def __init__(self) -> None:
        self.nodes = [type_param_descriptor__Branch("root"), type_param_descriptor__Leaf("a", 1), type_param_descriptor__Leaf("b", 2), type_param_descriptor__Branch("mid")]

    def all_of[T: type_param_descriptor__Node](self, node_type: type[T]) -> list[T]:
        return type_param_descriptor__find_all(self.nodes, node_type)


def test_free_function_returns_instances() -> None:
    nodes: list[type_param_descriptor__Node] = [type_param_descriptor__Branch("root"), type_param_descriptor__Leaf("a", 1), type_param_descriptor__Leaf("b", 2)]
    leaves = type_param_descriptor__find_all(nodes, type_param_descriptor__Leaf)
    assert len(leaves) == 2
    assert leaves[0].weight == 1
    assert leaves[1].weight == 2
    assert len(type_param_descriptor__find_all(nodes, type_param_descriptor__Branch)) == 1
    assert len(type_param_descriptor__find_all(nodes, type_param_descriptor__Node)) == 3


def test_optional_result() -> None:
    nodes: list[type_param_descriptor__Node] = [type_param_descriptor__Branch("root"), type_param_descriptor__Leaf("a", 1)]
    first = type_param_descriptor__find_first(nodes, type_param_descriptor__Leaf)
    assert first is not None
    assert first.weight == 1
    assert type_param_descriptor__find_first([type_param_descriptor__Branch("only")], type_param_descriptor__Leaf) is None


def test_method_with_own_type_parameter() -> None:
    tree = type_param_descriptor__Tree()
    assert [leaf.weight for leaf in tree.all_of(type_param_descriptor__Leaf)] == [1, 2]
    assert len(tree.all_of(type_param_descriptor__Branch)) == 2


class type_param_descriptor__Box[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item


class type_param_descriptor__SubBox[T](type_param_descriptor__Box[T]):
    pass


def type_param_descriptor__count[T](items: list[object], node_type: type[T]) -> int:
    return len(type_param_descriptor__find_any(items, node_type))


def type_param_descriptor__find_any[T](items: list[object], node_type: type[T]) -> list[T]:
    found: list[T] = []
    for x in items:
        if isinstance(x, node_type):
            found.append(cast(T, x))
    return found


def test_generic_class_argument() -> None:
    # A generic class without properties has the runtime's shared class object, which names no instance type, so
    # these calls spell both template arguments -- forwarded through `count`'s own `type[T]` too.
    items: list[object] = [type_param_descriptor__Box[int](1), type_param_descriptor__SubBox[int](2),
                           type_param_descriptor__Box[str]("s")]
    boxes = type_param_descriptor__find_any(items, type_param_descriptor__Box[int])
    assert len(boxes) == 2 and boxes[1].item == 2
    assert type_param_descriptor__count(items, type_param_descriptor__SubBox[int]) == 1
    assert type_param_descriptor__count(items, type_param_descriptor__Box[str]) == 1
    assert type(boxes[0]) is type_param_descriptor__Box[int] and type(boxes[1]) is type_param_descriptor__SubBox[int]
    assert type(boxes[0]) is not type_param_descriptor__Box[str]


def __main__() -> int:
    test_free_function_returns_instances()
    test_optional_result()
    test_method_with_own_type_parameter()
    test_generic_class_argument()
    print("type_param_descriptor_instance: all checks passed")
    return 0
