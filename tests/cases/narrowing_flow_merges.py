# natpy-test: kind=case expect=run
# summary: how narrowing facts flow across statements -- an `if`/`else` merge where both arms
#   leave the same key non-null, guard clauses (`return`/`continue`) and their `not`/`or` forms,
#   assignment narrowing, a narrowed local rewritten inside the narrowed region (and read back
#   after it), a loop body that rebinds the narrowed name, and a pre-declared loop variable
# exercises: 01-type-system/nullability.md §4
from __future__ import annotations
from test_registry import ITestRegistry


class Base:
    tag: int

    def __init__(self, tag: int) -> None:
        self.tag = tag


class Node(Base):
    value: int

    def __init__(self, value: int) -> None:
        super().__init__(1)
        self.value = value


def ensure_then_use(x: Base | None) -> int:
    # Both arms of the (implicit) branch leave `x` non-null, so the code after it does too.
    if x is None:
        x = Base(7)

    return x.tag


def guard_clause(x: Base | None) -> int:
    if x is None:
        return -1

    return x.tag


def guard_clause_not(x: Base | None) -> int:
    if not x:
        return -1

    return x.tag


def guard_clause_isinstance(b: Base) -> int:
    if not isinstance(b, Node):
        return -1

    return b.value


def guard_clause_or(x: Base | None, y: Base | None) -> int:
    # `not (A or B)` leaves both operands' false outcomes in force.
    if x is None or y is None:
        return -1

    return x.tag + y.tag


def guard_continue(items: list[Base | None]) -> int:
    total = 0
    for item in items:
        if item is None:
            continue

        total += item.tag

    return total


def assignment_narrowing(flag: bool) -> int:
    x: Base | None = None
    if flag:
        x = Base(3)
        return x.tag

    return 0


def reassigned_inside_region(x: Base | None, y: Base, flag: bool) -> int:
    # The write inside the narrowed region targets `x` itself, so the read after the region sees
    # the new value.
    if x is not None:
        if flag:
            x = y

    return x.tag if x is not None else -1


def rebound_in_loop(start: Base | None, steps: list[Base | None]) -> int:
    # A key the loop body rebinds isn't narrowed at the loop head.
    node = start
    seen = 0
    for step in steps:
        if node is not None:
            seen += node.tag

        node = step

    return seen


def predeclared_loop_var(items: list[Base]) -> int:
    total = 0
    child: Base
    for child in items:
        if isinstance(child, Node):
            total += child.value

    return total


def predeclared_loop_var_yield(items: list[Base]) -> list[Node]:
    result: list[Node] = []
    child: Base
    for child in items:
        if isinstance(child, Node):
            result.append(child)

    return result


def narrowing_stops_at_reassignment(x: Base | None) -> int:
    if x is None:
        return -1

    tag = x.tag
    x = None
    return tag if x is None else 0


def test_merges_and_guards() -> None:
    assert ensure_then_use(Base(2)) == 2
    assert ensure_then_use(None) == 7
    assert guard_clause(Base(4)) == 4
    assert guard_clause(None) == -1
    assert guard_clause_not(Base(4)) == 4
    assert guard_clause_not(None) == -1
    assert guard_clause_isinstance(Node(5)) == 5
    assert guard_clause_isinstance(Base(5)) == -1
    assert guard_clause_or(Base(1), Base(2)) == 3
    assert guard_clause_or(None, Base(2)) == -1
    assert guard_clause_or(Base(1), None) == -1
    items: list[Base | None] = [Base(1), None, Base(2)]
    assert guard_continue(items) == 3


def test_assignments_and_loops() -> None:
    assert assignment_narrowing(True) == 3
    assert assignment_narrowing(False) == 0
    assert reassigned_inside_region(Base(1), Base(2), True) == 2
    assert reassigned_inside_region(Base(1), Base(2), False) == 1
    assert reassigned_inside_region(None, Base(2), True) == -1
    steps: list[Base | None] = [Base(2), None, Base(3)]
    assert rebound_in_loop(Base(1), steps) == 3
    assert rebound_in_loop(None, steps) == 2
    assert narrowing_stops_at_reassignment(Base(8)) == 8
    assert narrowing_stops_at_reassignment(None) == -1


def test_predeclared_loop_var() -> None:
    items: list[Base] = [Node(1), Base(0), Node(2)]
    assert predeclared_loop_var(items) == 3
    assert len(predeclared_loop_var_yield(items)) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_merges_and_guards, test_merges_and_guards.__name__)
    registry.add_test_method(test_assignments_and_loops, test_assignments_and_loops.__name__)
    registry.add_test_method(test_predeclared_loop_var, test_predeclared_loop_var.__name__)
