# natpy-test: kind=case expect=run
# summary: control-flow narrowing through boolean operators and expression-level conditions --
#   `and`/`or` chains (each operand narrowed by the ones before it, both outcomes), `not (...)`
#   De Morgan, conditional expressions (both arms), `while` conditions (body and after the loop),
#   comprehension `if` clauses, and `assert`, for both `is not None` and `isinstance()` narrowing
# exercises: 01-type-system/nullability.md §4
from __future__ import annotations
from typing import Callable
from typing import Iterable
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


class Special(Base):
    @property
    def flag(self) -> bool:
        return self.tag > 0


def isinstance_and_chain(child: Base) -> bool:
    # The later conjunct sees `child` narrowed to Node by the earlier one.
    return isinstance(child, Node) and child.value > 1


def isinstance_and_chain_call_arg(items: list[Base], hit_test: Callable[[Node], bool]) -> list[Node]:
    result: list[Node] = []
    for child in items:
        # ...and so do a call argument in a later conjunct and the `if` body.
        if isinstance(child, Node) and hit_test(child):
            result.append(child)

    return result


def negated_and_chain(b: Base) -> bool:
    # `not (A and B)`: the else branch is where A and B both held.
    if not (isinstance(b, Special) and b.flag):
        return False

    return b.flag


def or_chain_else(b: Base | None) -> int:
    # Neither operand of an `or` proves anything on its own true path, but the false path proves
    # both: `b` is a non-null Node for the whole else branch.
    if b is None or not isinstance(b, Node):
        return -1

    return b.value


def or_chain_second_operand(b: Base | None) -> int:
    # The second operand of an `or` runs only when the first came out false.
    return -1 if b is None or b.tag == 0 else b.tag


def and_chain_value(a: Node | None, b: Node | None) -> int:
    # Two names narrowed by two conjuncts of the same chain.
    if a is not None and b is not None and a.value < b.value:
        return b.value

    return 0


def ternary_attribute(holder: Holder) -> int:
    return holder.count if holder.count is not None else 0


def ternary_isinstance(b: Base) -> int:
    return b.value if isinstance(b, Node) and b.value > 0 else -1


def ternary_else_arm(b: Base | None) -> int:
    # The else arm of `x is None` knows `x` is not None.
    return 0 if b is None else b.tag


class Holder:
    count: int | None

    def __init__(self, count: int | None) -> None:
        self.count = count


def while_condition(chain: list[Base], start: Base | None) -> int:
    # The loop body sees the condition's narrowing on every iteration...
    seen = 0
    node: Base | None = start
    while node is not None and seen < len(chain):
        seen += node.tag
        node = chain[seen] if seen < len(chain) else None

    return seen


def while_until_not_none(values: list[int]) -> int:
    # ...and the code after the loop sees what the condition being false proves.
    found: int | None = None
    i = 0
    while found is None and i < len(values):
        if values[i] > 1:
            found = values[i]

        i += 1

    if found is None:
        return -1

    return found


def comprehension_if(items: list[Base]) -> list[int]:
    return [child.value for child in items if isinstance(child, Node) and child.value > 1]


def comprehension_if_nullable(items: list[Base | None]) -> list[int]:
    return [child.tag for child in items if child is not None]


def truthy_nullable_int(x: int | None) -> str:
    # A truthy test narrows away None -- and is real `bool(x)`: a present 0 is falsy.
    if x:
        return "t"

    return "f"


def truthy_nullable_int_and(x: int | None, y: int) -> int:
    if x and y > 0:
        return x + y

    return -1


def assert_and_chain(b: Base | None) -> int:
    assert b is not None and isinstance(b, Node)
    return b.value


def sum_values(items: Iterable[Node]) -> int:
    total = 0
    for item in items:
        total += item.value

    return total


def test_and_or_chains() -> None:
    assert isinstance_and_chain(Node(2))
    assert not isinstance_and_chain(Node(1))
    assert not isinstance_and_chain(Base(0))
    items: list[Base] = [Node(1), Base(0), Node(2), Node(3)]
    assert sum_values(isinstance_and_chain_call_arg(items, lambda n: n.value > 1)) == 5
    assert and_chain_value(Node(1), Node(2)) == 2
    assert and_chain_value(Node(3), Node(2)) == 0
    assert and_chain_value(None, Node(2)) == 0
    assert and_chain_value(Node(1), None) == 0


def test_negation_and_or_else() -> None:
    assert negated_and_chain(Special(1))
    assert not negated_and_chain(Special(0))
    assert not negated_and_chain(Base(1))
    assert or_chain_else(Node(7)) == 7
    assert or_chain_else(Base(1)) == -1
    assert or_chain_else(None) == -1
    assert or_chain_second_operand(Base(4)) == 4
    assert or_chain_second_operand(Base(0)) == -1
    assert or_chain_second_operand(None) == -1


def test_conditional_expressions() -> None:
    assert ternary_attribute(Holder(5)) == 5
    assert ternary_attribute(Holder(None)) == 0
    assert ternary_isinstance(Node(4)) == 4
    assert ternary_isinstance(Node(0)) == -1
    assert ternary_isinstance(Base(9)) == -1
    assert ternary_else_arm(Base(3)) == 3
    assert ternary_else_arm(None) == 0


def test_loops_and_comprehensions() -> None:
    assert while_condition([Base(1), Base(1), Base(1)], Base(1)) == 3
    assert while_condition([Base(1)], None) == 0
    assert while_until_not_none([0, 1, 4, 5]) == 4
    assert while_until_not_none([0, 1]) == -1
    items: list[Base] = [Node(1), Base(0), Node(2), Node(3)]
    assert comprehension_if(items) == [2, 3]
    nullable: list[Base | None] = [Base(1), None, Base(2)]
    assert comprehension_if_nullable(nullable) == [1, 2]


def test_truthy_tests() -> None:
    assert truthy_nullable_int(3) == "t"
    assert truthy_nullable_int(0) == "f"
    assert truthy_nullable_int(None) == "f"
    assert truthy_nullable_int_and(2, 3) == 5
    assert truthy_nullable_int_and(0, 3) == -1
    assert truthy_nullable_int_and(None, 3) == -1
    assert truthy_nullable_int_and(2, 0) == -1


def test_assert_chain() -> None:
    assert assert_and_chain(Node(8)) == 8


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_and_or_chains, test_and_or_chains.__name__)
    registry.add_test_method(test_negation_and_or_else, test_negation_and_or_else.__name__)
    registry.add_test_method(test_conditional_expressions, test_conditional_expressions.__name__)
    registry.add_test_method(test_loops_and_comprehensions, test_loops_and_comprehensions.__name__)
    registry.add_test_method(test_truthy_tests, test_truthy_tests.__name__)
    registry.add_test_method(test_assert_chain, test_assert_chain.__name__)
