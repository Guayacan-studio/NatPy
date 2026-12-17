# natpy-test: kind=case expect=run
# summary: `is`/`is not` identity comparison against bare `self` inside a for-loop body must emit the raw `this` pointer, not `this.operator->()`
# exercises: value-vs-reference.md, control-flow.md, operators-dunders.md

from __future__ import annotations
from test_registry import ITestRegistry


class Node:
    _parent: Node | None

    def __init__(self) -> None:
        self._parent = None

    def check(self, others: list[Node]) -> int:
        count = 0
        for other in others:
            current = other._parent
            if current is not None and current is not self:
                count += 1
        return count


def test_for_loop_self_identity_compare() -> None:
    n = Node()
    other1 = Node()
    other2 = Node()
    other1._parent = n
    other2._parent = other2
    others: list[Node] = [other1, other2]
    assert n.check(others) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_for_loop_self_identity_compare,
                              test_for_loop_self_identity_compare.__name__)
