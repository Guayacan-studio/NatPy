# natpy-test: kind=case expect=run
# summary: a for-loop target pre-declared with a bare annotation binds the *existing* variable each iteration (Python leaks the loop variable) instead of being shadowed by a fresh declaration, for primitive, reference and destructured element types, over list/range/generator/abstract iterables
# exercises: 03-semantics/control-flow.md, 02-type-system/nullability.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Iterator, Sequence


class Node:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def counter(n: int) -> Iterator[int]:
    i: int = 0
    while i < n:
        yield i
        i = i + 1


def test_predeclared_reference_target_over_list() -> None:
    children: list[Node] = [Node("a"), Node("b")]
    child: Node
    child = children[0]
    names: list[str] = []
    for child in children:
        names.append(child.name)
    assert len(names) == 2
    assert names[0] == "a"
    assert names[1] == "b"
    assert child.name == "b"


def test_inferred_reference_target_over_list() -> None:
    children: list[Node] = [Node("a"), Node("b")]
    names: list[str] = []
    for child in children:
        names.append(child.name)
    assert len(names) == 2
    assert names[1] == "b"


def test_predeclared_primitive_target_over_list() -> None:
    values: list[int] = [1, 2, 3]
    v: int
    v = 0
    total: int = 0
    for v in values:
        total = total + v
    assert total == 6
    assert v == 3


def test_predeclared_primitive_target_over_range() -> None:
    i: int
    i = 0
    total: int = 0
    for i in range(4):
        total = total + i
    assert total == 6
    assert i == 3


def test_predeclared_target_over_generator() -> None:
    n: int
    n = 0
    total: int = 0
    for n in counter(4):
        total = total + n
    assert total == 6
    assert n == 3


def take(items: Sequence[int]) -> int:
    v: int
    last: int = -1
    for v in items:
        last = v
    return last


def test_predeclared_target_over_abstract_sequence() -> None:
    assert take([7, 8, 9]) == 9


def test_predeclared_target_over_str() -> None:
    c: str
    c = ""
    seen: list[str] = []
    for c in "ab":
        seen.append(c)
    assert len(seen) == 2
    assert c == "b"


def test_predeclared_target_over_dict() -> None:
    d: dict[str, int] = {}
    d["a"] = 1
    d["b"] = 2
    k: str
    total: int = 0
    for k in d:
        total = total + d[k]
    assert total == 3


def test_empty_iterable_leaves_predeclared_primitive_untouched() -> None:
    values: list[int] = []
    v: int = -1
    for v in values:
        v = 100
    assert v == -1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_predeclared_reference_target_over_list, test_predeclared_reference_target_over_list.__name__)
    registry.add_test_method(test_inferred_reference_target_over_list, test_inferred_reference_target_over_list.__name__)
    registry.add_test_method(test_predeclared_primitive_target_over_list, test_predeclared_primitive_target_over_list.__name__)
    registry.add_test_method(test_predeclared_primitive_target_over_range, test_predeclared_primitive_target_over_range.__name__)
    registry.add_test_method(test_predeclared_target_over_generator, test_predeclared_target_over_generator.__name__)
    registry.add_test_method(test_predeclared_target_over_abstract_sequence, test_predeclared_target_over_abstract_sequence.__name__)
    registry.add_test_method(test_predeclared_target_over_str, test_predeclared_target_over_str.__name__)
    registry.add_test_method(test_predeclared_target_over_dict, test_predeclared_target_over_dict.__name__)
    registry.add_test_method(test_empty_iterable_leaves_predeclared_primitive_untouched, test_empty_iterable_leaves_predeclared_primitive_untouched.__name__)
