# natpy-test: kind=case expect=run
# summary: an unannotated local first bound to a bare `None` takes `T | None` from the first non-None value
#   later assigned to it (mypy's partial None type) -- completed inside a loop, in an if/else, in a while loop,
#   in a constrained-generic method, with a reference-class value, and with a read of the None value before the
#   completing assignment
# exercises: 01-type-system/nullability.md
from __future__ import annotations

from test_registry import ITestRegistry


class Node:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def first_positive(xs: list[float]) -> float:
    val = None
    for i, x in enumerate(xs):
        if x > 0.0:
            val = x
            break

    assert val is not None
    return val


class Picker[T: (float, int)]:
    def first_positive(self, xs: list[T]) -> T:
        val = None
        for x in xs:
            if x > 0:
                val = x
                break

        assert val is not None
        return val


def pick_branch(flag: bool) -> int:
    found = None
    if flag:
        found = 3
    else:
        found = 4
    return found + 1


def last_even(xs: list[int]) -> int | None:
    best = None
    i = 0
    while i < len(xs):
        if xs[i] % 2 == 0:
            best = xs[i]
        i += 1
    return best


def find_node(nodes: list[Node], name: str) -> str:
    hit = None
    for n in nodes:
        if hit is None and n.name == name:
            hit = n
    if hit is None:
        return "missing"
    return hit.name


def test_completed_in_loop() -> None:
    assert first_positive([-1.0, 2.5, 3.0]) == 2.5
    assert Picker[float]().first_positive([0.0, 1.5]) == 1.5
    assert Picker[int]().first_positive([0, -2, 7]) == 7


def test_completed_in_branches() -> None:
    assert pick_branch(True) == 4
    assert pick_branch(False) == 5


def test_completed_in_while() -> None:
    assert last_even([1, 2, 3, 4, 5]) == 4
    assert last_even([1, 3]) is None


def test_reference_value_read_before_completion() -> None:
    nodes = [Node("a"), Node("b"), Node("b")]
    assert find_node(nodes, "b") == "b"
    assert find_node(nodes, "z") == "missing"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_completed_in_loop, test_completed_in_loop.__name__)
    registry.add_test_method(test_completed_in_branches, test_completed_in_branches.__name__)
    registry.add_test_method(test_completed_in_while, test_completed_in_while.__name__)
    registry.add_test_method(test_reference_value_read_before_completion,
                             test_reference_value_read_before_completion.__name__)
