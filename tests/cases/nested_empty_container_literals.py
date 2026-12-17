# natpy-test: kind=case expect=run
# summary: an empty container literal nested inside an annotated outer container keeps the declared element type
# exercises: collections.md, value-vs-reference.md

from __future__ import annotations
from test_registry import ITestRegistry


def nested_empty__row_count(rows: list[list[int]]) -> int:
    return len(rows)


def test_nested_empty_container_literals() -> None:
    # An empty nested literal has no elements of its own to infer from, so it
    # has to take the element type from the slot it is being written into --
    # in any position, and at any depth.
    middle: list[list[int]] = [[2, 3], [], [4]]
    assert len(middle) == 3
    assert len(middle[1]) == 0

    only_empty: list[list[int]] = [[]]
    assert len(only_empty) == 1

    deep: list[list[list[int]]] = [[[1]], [[]]]
    assert len(deep) == 2

    # As a dict value, which the outer retarget used to skip entirely.
    by_name: dict[str, list[int]] = {"a": [1], "b": []}
    assert len(by_name) == 2
    assert len(by_name["b"]) == 0

    nested_dict: dict[str, dict[str, int]] = {"a": {}, "b": {"x": 1}}
    assert len(nested_dict) == 2

    dicts_in_list: list[dict[str, int]] = [{"a": 1}, {}]
    assert len(dicts_in_list) == 2

    # Python has no empty-set literal, so a nested empty set is a bare
    # constructor call -- it needs the same retargeting as a literal.
    sets: list[set[int]] = [{1}, set()]
    assert len(sets) == 2
    lists: list[list[int]] = [[1], list()]
    assert len(lists) == 2

    # And in an argument position, not just an annotated assignment.
    assert nested_empty__row_count([[1], []]) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_nested_empty_container_literals,
                             test_nested_empty_container_literals.__name__)
