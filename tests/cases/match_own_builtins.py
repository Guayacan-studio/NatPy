# natpy-test: kind=case expect=run
# summary: Patterns mean the builtins whatever the module and the function call their own: `isinstance`, `len`, `list`, `set`
# exercises: 03-semantics/pattern-matching.md

from __future__ import annotations

from dataclasses import dataclass

from test_registry import ITestRegistry


@dataclass
class Node:
    name: str
    items: list[int]


@dataclass
class set:  # noqa: A001
    """A class of the program, so its position is its field and not the object itself."""
    first: str


def isinstance(a: Node, b: Node) -> bool:  # noqa: A001
    return a.name == b.name


def len(n: Node) -> int:  # noqa: A001
    return -1


def shape(o: object) -> str:
    match o:
        case Node(name=n, items=[a, *rest]):
            return f"{n} {a} {rest}"
        case Node() as node:
            return f"{isinstance(node, node)} {len(node)}"
        case set(first):
            return first
        case _:
            return "?"


def local_names(xs: list[int]) -> int:
    list = 3
    match xs:
        case [_, *rest]:
            total = list
            for x in rest:
                total += x
            return total
        case _:
            return list


def test_own_builtins() -> None:
    assert shape(Node("n", [1, 2, 3])) == "n 1 [2, 3]"
    assert shape(Node("m", [])) == "True -1"
    assert shape(set("own")) == "own" and shape(4) == "?"
    assert local_names([1, 2, 3]) == 8 and local_names([]) == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_own_builtins, test_own_builtins.__name__)
