# natpy-test: kind=case expect=run
# summary: a tuple of handles (`str`, a class) indexed with a runtime index (negative, out of range, from an
#   expression) selects only that slot, and every `range(...)` step form -- omitted, positive and negative
#   literal, a variable -- in `for` loops and comprehensions iterates exactly as CPython does
# exercises: 02-runtime-library/tuple.md, 03-semantics/control-flow.md
from __future__ import annotations

from test_registry import ITestRegistry


class Node:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def pick_str(names: tuple[str, str, str], i: int) -> str:
    return names[i]


def pick_node(nodes: tuple[Node, Node], i: int) -> Node:
    return nodes[i]


def pick_checked(names: tuple[str, str, str], i: int) -> str:
    try:
        return names[i]
    except IndexError:
        return "<oob>"


def collect(start: int, stop: int, step: int) -> list[int]:
    out: list[int] = []
    for i in range(start, stop, step):
        out.append(i)
    return out


def test_handle_slot_index() -> None:
    names = ("alpha", "beta", "gamma")
    assert pick_str(names, 0) == "alpha"
    assert pick_str(names, 2) == "gamma"
    assert pick_str(names, -1) == "gamma"
    assert pick_str(names, -3) == "alpha"
    assert pick_str(names, len(names) - 2) == "beta"
    assert pick_checked(names, 3) == "<oob>"
    assert pick_checked(names, -4) == "<oob>"
    a = Node("a")
    b = Node("b")
    pair = (a, b)
    assert pick_node(pair, 0) is a
    assert pick_node(pair, 1) is b
    assert pick_node(pair, -1) is b
    assert pick_node(pair, -2).name == "a"
    caught = False
    try:
        pick_node(pair, 2)
    except IndexError as e:
        caught = True
        assert str(e) == "tuple index out of range"
    assert caught
    total = ""
    for i in range(len(names)):
        total += names[i]
    assert total == "alphabetagamma"


def test_range_literal_steps() -> None:
    r1: list[int] = []
    for i in range(5):
        r1.append(i)
    assert r1 == [0, 1, 2, 3, 4]
    r2: list[int] = []
    for i in range(2, 9, 3):
        r2.append(i)
    assert r2 == [2, 5, 8]
    r3: list[int] = []
    for i in range(10, 0, -3):
        r3.append(i)
    assert r3 == [10, 7, 4, 1]
    r4: list[int] = []
    for i in range(3, 3, 2):
        r4.append(i)
    assert r4 == []
    r5: list[int] = []
    for i in range(0, 3, -1):
        r5.append(i)
    assert r5 == []
    r6: list[int] = []
    for i in range(5, 0, -1):
        r6.append(i)
    assert r6 == [5, 4, 3, 2, 1]
    r7: list[int] = []
    for i in range(0, 10, 4):
        i = i * 100
        r7.append(i)
    assert r7 == [0, 400, 800]


def test_range_variable_steps() -> None:
    assert collect(0, 10, 3) == [0, 3, 6, 9]
    assert collect(10, 0, -4) == [10, 6, 2]
    assert collect(0, 0, 1) == []
    assert collect(5, 0, 1) == []
    k = 2
    out: list[int] = []
    for i in range(1, 8, k):
        out.append(i)
    assert out == [1, 3, 5, 7]
    k = -k
    out2: list[int] = []
    for i in range(7, 0, k):
        out2.append(i)
    assert out2 == [7, 5, 3, 1]


def test_range_comprehensions() -> None:
    assert [i for i in range(4)] == [0, 1, 2, 3]
    assert [i for i in range(1, 10, 4)] == [1, 5, 9]
    assert [i for i in range(9, 0, -4)] == [9, 5, 1]
    k = 3
    assert [i * 2 for i in range(0, 10, k)] == [0, 6, 12, 18]
    assert [i for i in range(6, 0, -k)] == [6, 3]
    assert {i % 3 for i in range(0, 12, 2)} == {0, 1, 2}
    assert sum(i for i in range(10, 0, -2)) == 30

class Cursor:
    pos: int

    def __init__(self) -> None:
        self.pos = -1


def test_range_into_non_name_target() -> None:
    # The loop target is a subscript or an attribute, not a plain name: each value is stored through it.
    items = [1, 2, 3]
    for items[2] in range(5, 7):
        pass
    assert items == [1, 2, 6]
    c = Cursor()
    for c.pos in range(3, 0, -1):
        pass
    assert c.pos == 1
    seen: list[int] = []
    for items[0] in range(0, 6, 2):
        seen.append(items[0])
    assert seen == [0, 2, 4]
    for items[1] in range(0):
        pass
    assert items[1] == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_handle_slot_index, test_handle_slot_index.__name__)
    registry.add_test_method(test_range_literal_steps, test_range_literal_steps.__name__)
    registry.add_test_method(test_range_variable_steps, test_range_variable_steps.__name__)
    registry.add_test_method(test_range_comprehensions, test_range_comprehensions.__name__)
    registry.add_test_method(test_range_into_non_name_target, test_range_into_non_name_target.__name__)
