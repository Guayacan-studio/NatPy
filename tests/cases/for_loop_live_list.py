# natpy-test: kind=case expect=run
# summary: a for-loop over a list iterates the *live* list index-by-index (CPython semantics): items appended during the loop are visited, removals end/shift iteration, and rebinding the source name mid-loop does not retarget the iteration -- for reference, @value_type, float and bool elements alike; a body that cannot change the list (a frozen loop, its length and storage read once) sees the same elements, through break/continue/else, nested loops over the same list and field stores
# exercises: 03-semantics/control-flow.md, 05-stdlib/builtins.md, 04-compiler-internals/refcount-elision.md

from __future__ import annotations
from dataclasses import dataclass
from test_registry import ITestRegistry
from natpy import value_type


class Node:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def test_append_during_iteration_is_visited() -> None:
    items: list[int] = [1, 2]
    seen: list[int] = []
    for v in items:
        seen.append(v)
        if v < 3:
            items.append(v + 2)
    assert len(seen) == 4
    assert seen[0] == 1
    assert seen[1] == 2
    assert seen[2] == 3
    assert seen[3] == 4
    assert len(items) == 4


def test_extend_during_iteration_is_visited() -> None:
    items: list[int] = [1]
    seen: list[int] = []
    for v in items:
        seen.append(v)
        if v == 1:
            items.extend([2, 3])
    assert len(seen) == 3
    assert seen[2] == 3


def test_pop_during_iteration_ends_early() -> None:
    items: list[int] = [1, 2, 3, 4]
    seen: list[int] = []
    for v in items:
        seen.append(v)
        items.pop()
    assert len(seen) == 2
    assert seen[0] == 1
    assert seen[1] == 2
    assert len(items) == 2


def test_remove_during_iteration_skips() -> None:
    items: list[int] = [1, 2, 3, 4]
    seen: list[int] = []
    for v in items:
        seen.append(v)
        if v == 1:
            items.remove(1)
    assert len(seen) == 3
    assert seen[0] == 1
    assert seen[1] == 3
    assert seen[2] == 4


def test_rebinding_source_does_not_retarget() -> None:
    items: list[int] = [1, 2, 3]
    seen: list[int] = []
    for v in items:
        seen.append(v)
        items = [9, 9, 9, 9, 9]
    assert len(seen) == 3
    assert seen[2] == 3
    assert len(items) == 5


def test_reference_element_type_append_during_iteration() -> None:
    nodes: list[Node] = [Node("a")]
    names: list[str] = []
    for n in nodes:
        names.append(n.name)
        if n.name == "a":
            nodes.append(Node("b"))
    assert len(names) == 2
    assert names[0] == "a"
    assert names[1] == "b"


def test_nested_loops_over_growing_lists() -> None:
    outer: list[int] = [1, 2]
    total: int = 0
    for a in outer:
        inner: list[int] = [a]
        for b in inner:
            total = total + b
            if b < 3:
                inner.append(b + 3)
    assert total == 1 + 4 + 2 + 5


def test_empty_list_body_never_runs() -> None:
    items: list[int] = []
    count: int = 0
    for v in items:
        count = count + 1
    assert count == 0


@dataclass(frozen=True)
@value_type
class Rec:
    x: float
    hp: float


class Acc:
    total: float

    def __init__(self) -> None:
        self.total = 0.0


def frozen_sum(items: list[Rec]) -> float:
    total = 0.0
    for r in items:
        total += r.hp
    return total


def frozen_column(items: list[float]) -> float:
    total = 0.0
    for v in items:
        total += v
    return total


def test_frozen_loops_over_value_and_primitive_lists() -> None:
    recs: list[Rec] = []
    for i in range(10):
        recs.append(Rec(float(i), float(i % 3)))
    assert frozen_sum(recs) == 9.0
    built = [Rec(r.x, r.hp + 1.0) for r in recs]
    assert frozen_sum(built) == 19.0
    assert frozen_sum([]) == 0.0
    assert frozen_column([0.5, 1.5, 2.0]) == 4.0
    flags: list[bool] = [True, False, True]
    count = 0
    for f in flags:
        if f:
            count += 1
    assert count == 2


def test_frozen_loop_control_flow_and_nesting() -> None:
    recs: list[Rec] = [Rec(1.0, 1.0), Rec(2.0, -1.0), Rec(3.0, 4.0), Rec(4.0, 8.0)]
    acc = Acc()
    seen = 0
    for r in recs:
        if r.hp < 0.0:
            continue
        if r.x > 3.0:
            break
        acc.total = acc.total + r.hp  # a field store cannot change the list
        seen += 1
    else:
        seen = -1
    assert seen == 2 and acc.total == 5.0
    pairs = 0
    for a in recs:
        for b in recs:
            if a.x < b.x:
                pairs += 1
    assert pairs == 6
    found = 0.0
    for r in recs:
        found = r.x
    else:
        found = found + 10.0
    assert found == 14.0


def test_value_element_list_mutated_in_loop() -> None:
    recs: list[Rec] = [Rec(1.0, 1.0)]
    seen: list[float] = []
    for r in recs:
        seen.append(r.x)
        if r.x < 3.0:
            recs.append(Rec(r.x + 1.0, 0.0))
    assert seen == [1.0, 2.0, 3.0]
    vals: list[float] = [1.0, 2.0, 3.0, 4.0]
    got: list[float] = []
    for v in vals:
        got.append(v)
        vals.pop()
    assert got == [1.0, 2.0]
    grid: list[float] = [1.0, 2.0, 3.0]
    for i in range(len(grid)):
        for v in grid:
            grid[i] = v  # a subscript store makes the inner loop live
    assert grid == [3.0, 3.0, 3.0]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_append_during_iteration_is_visited, test_append_during_iteration_is_visited.__name__)
    registry.add_test_method(test_extend_during_iteration_is_visited, test_extend_during_iteration_is_visited.__name__)
    registry.add_test_method(test_pop_during_iteration_ends_early, test_pop_during_iteration_ends_early.__name__)
    registry.add_test_method(test_remove_during_iteration_skips, test_remove_during_iteration_skips.__name__)
    registry.add_test_method(test_rebinding_source_does_not_retarget, test_rebinding_source_does_not_retarget.__name__)
    registry.add_test_method(test_reference_element_type_append_during_iteration, test_reference_element_type_append_during_iteration.__name__)
    registry.add_test_method(test_nested_loops_over_growing_lists, test_nested_loops_over_growing_lists.__name__)
    registry.add_test_method(test_empty_list_body_never_runs, test_empty_list_body_never_runs.__name__)
    registry.add_test_method(test_frozen_loops_over_value_and_primitive_lists,
                             test_frozen_loops_over_value_and_primitive_lists.__name__)
    registry.add_test_method(test_frozen_loop_control_flow_and_nesting, test_frozen_loop_control_flow_and_nesting.__name__)
    registry.add_test_method(test_value_element_list_mutated_in_loop, test_value_element_list_mutated_in_loop.__name__)
