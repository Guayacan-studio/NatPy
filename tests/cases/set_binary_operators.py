# natpy-test: kind=case expect=run
# summary: set[T]/frozenset[T] binary set-algebra operators (& | - ^) between two same-typed operands resolve to the forward dunder instead of colliding with the reflected one
# exercises: 03-semantics/operators-dunders.md, 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry


def test_set_intersection() -> None:
    a: set[int] = {1, 2, 3}
    b: set[int] = {2, 3, 4}
    c: set[int] = a & b
    assert len(c) == 2
    assert 2 in c
    assert 3 in c
    assert 1 not in c


def test_set_union() -> None:
    a: set[int] = {1, 2}
    b: set[int] = {2, 3}
    c: set[int] = a | b
    assert len(c) == 3
    assert 1 in c
    assert 3 in c


def test_set_difference() -> None:
    a: set[int] = {1, 2, 3}
    b: set[int] = {2, 3, 4}
    c: set[int] = a - b
    assert len(c) == 1
    assert 1 in c


def test_set_symmetric_difference() -> None:
    a: set[int] = {1, 2, 3}
    b: set[int] = {2, 3, 4}
    c: set[int] = a ^ b
    assert len(c) == 2
    assert 1 in c
    assert 4 in c


def test_set_operands_are_not_mutated() -> None:
    a: set[int] = {1, 2}
    b: set[int] = {2, 3}
    i: set[int] = a & b
    u: set[int] = a | b
    d: set[int] = a - b
    x: set[int] = a ^ b
    assert len(i) == 1
    assert len(u) == 3
    assert len(d) == 1
    assert len(x) == 2
    assert len(a) == 2
    assert len(b) == 2


def test_frozenset_operators() -> None:
    a: frozenset[int] = frozenset({1, 2, 3})
    b: frozenset[int] = frozenset({2, 3, 4})
    assert len(a & b) == 2
    assert len(a | b) == 4
    assert len(a - b) == 1
    assert len(a ^ b) == 2
    inter: frozenset[int] = a & b
    assert 2 in inter
    assert 1 not in inter
    assert len(a) == 3
    assert len(b) == 3


def test_set_of_str_operators() -> None:
    a: set[str] = {"x", "y"}
    b: set[str] = {"y", "z"}
    c: set[str] = a & b
    assert len(c) == 1
    assert "y" in c


def test_chained_set_operators() -> None:
    a: set[int] = {1, 2, 3, 4}
    b: set[int] = {2, 3, 4, 5}
    c: set[int] = {3, 4, 5, 6}
    d: set[int] = a & b & c
    assert len(d) == 2
    assert 3 in d
    assert 4 in d
    e: set[int] = (a | b) - c
    assert len(e) == 2
    assert 1 in e
    assert 2 in e


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_set_intersection, test_set_intersection.__name__)
    registry.add_test_method(test_set_union, test_set_union.__name__)
    registry.add_test_method(test_set_difference, test_set_difference.__name__)
    registry.add_test_method(test_set_symmetric_difference, test_set_symmetric_difference.__name__)
    registry.add_test_method(test_set_operands_are_not_mutated, test_set_operands_are_not_mutated.__name__)
    registry.add_test_method(test_frozenset_operators, test_frozenset_operators.__name__)
    registry.add_test_method(test_set_of_str_operators, test_set_of_str_operators.__name__)
    registry.add_test_method(test_chained_set_operators, test_chained_set_operators.__name__)
