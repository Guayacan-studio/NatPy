# natpy-test: kind=case expect=run
# summary: a negative isinstance guard (`if not isinstance(x, T): <exit>`) narrows x to T for the rest of the block, in the no-else, else-branch and loop-continue shapes, and stops narrowing at the end of the block that contains the guard
# exercises: 02-type-system/memory-model.md, 03-semantics/control-flow.md

from __future__ import annotations
from test_registry import ITestRegistry


class Shape:
    def area(self) -> int:
        return 0


class Square(Shape):
    side: int

    def __init__(self, side: int) -> None:
        self.side = side

    def area(self) -> int:
        return self.side * self.side


class Circle(Shape):
    r: int

    def __init__(self, r: int) -> None:
        self.r = r

    def area(self) -> int:
        return 3 * self.r * self.r


def side_or_default(s: Shape) -> int:
    if not isinstance(s, Square):
        return -1
    return s.side


def side_or_else(s: Shape) -> int:
    if not isinstance(s, Square):
        return -1
    else:
        return s.side * 2


def total_square_sides(shapes: list[Shape]) -> int:
    total: int = 0
    for s in shapes:
        if not isinstance(s, Square):
            continue
        total = total + s.side
    return total


def nested_guards(s: Shape, other: Shape) -> int:
    if not isinstance(s, Square):
        return -1
    if not isinstance(other, Circle):
        return s.side
    return s.side + other.r


def guard_then_base_call(s: Shape) -> int:
    if not isinstance(s, Circle):
        return 0
    # The narrowed name still answers the base class's own virtual method.
    return s.r + s.area()


def test_no_else_guard() -> None:
    assert side_or_default(Square(4)) == 4
    assert side_or_default(Circle(2)) == -1


def test_else_branch_guard() -> None:
    assert side_or_else(Square(3)) == 6
    assert side_or_else(Circle(1)) == -1


def test_continue_guard_in_loop() -> None:
    shapes: list[Shape] = [Square(2), Circle(5), Square(7)]
    assert total_square_sides(shapes) == 9


def test_nested_guards() -> None:
    assert nested_guards(Square(3), Circle(4)) == 7
    assert nested_guards(Square(3), Square(1)) == 3
    assert nested_guards(Circle(1), Circle(1)) == -1


def test_narrowed_name_keeps_base_behavior() -> None:
    assert guard_then_base_call(Circle(2)) == 14
    assert guard_then_base_call(Square(2)) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_no_else_guard, test_no_else_guard.__name__)
    registry.add_test_method(test_else_branch_guard, test_else_branch_guard.__name__)
    registry.add_test_method(test_continue_guard_in_loop, test_continue_guard_in_loop.__name__)
    registry.add_test_method(test_nested_guards, test_nested_guards.__name__)
    registry.add_test_method(test_narrowed_name_keeps_base_behavior, test_narrowed_name_keeps_base_behavior.__name__)
