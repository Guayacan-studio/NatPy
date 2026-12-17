# natpy-test: kind=case expect=run
# summary: a Python local is function-scoped, so a C++ declaration must enclose every read/write of the same value -- a local assigned on every arm of an if/elif/else or try/except (in a function, a constructor or a nested def) and read (or reassigned from itself) afterwards, a loop target, loop-body or with-body local read after the block, a value carried from one loop iteration to the next, and independent reuses of one name in sibling blocks
# exercises: 03-semantics/control-flow.md, 01-type-system/nullability.md
from __future__ import annotations

from typing import Iterator

from test_registry import ITestRegistry


class Node:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def if_else_self_reference(flag: bool) -> float:
    if flag:
        x = 1.0
    else:
        x = 3.0

    x = x * 10
    return x


def if_else_reference_local(flag: bool) -> str:
    if flag:
        n = Node("a")
    else:
        n = Node("b")

    n = Node(n.name + "!")
    return n.name


def elif_chain(k: int) -> str:
    if k == 0:
        s = "zero"
    elif k == 1:
        s = "one"
    else:
        s = "many"

    s += "?"
    return s


def nested_if(a: bool, b: bool) -> int:
    if a:
        if b:
            v = 1
        else:
            v = 2
    else:
        v = 3

    return v * 10


def try_except_both(s: str) -> int:
    try:
        v = int(s)
    except ValueError:
        v = -1

    return v


def try_except_finally(s: str) -> str:
    try:
        r = "p:" + s
    except ValueError:
        r = "err"
    finally:
        tag = "!"

    return r + tag


def list_target_after_loop(xs: list[int]) -> int:
    x = 0
    for x in xs:
        pass

    return x


def range_target_after_loop(n: int) -> int:
    i = 0
    for i in range(n):
        pass

    return i


def destructured_targets_after_loop(pairs: list[tuple[int, str]]) -> str:
    k = 0
    v = ""
    for k, v in pairs:
        pass

    return str(k) + v


def countdown(n: int) -> Iterator[int]:
    while n > 0:
        yield n
        n -= 1


def generator_target_after_loop(n: int) -> int:
    c = 0
    for c in countdown(n):
        pass

    return c


def loop_body_local_after_loop(n: int) -> int:
    i = 0
    square = 0
    while i < n:
        square = i * i
        i += 1

    return square


def break_value_after_loop(names: list[str], wanted: str) -> int:
    for idx, name in enumerate(names):
        if name == wanted:
            found = idx
            break
    else:
        found = -1

    return found


def carried_across_iterations(n: int) -> int:
    acc = 0
    for i in range(n):
        if i == 0:
            acc = 0
        else:
            acc = acc + i

    return acc


def previous_item(xs: list[int]) -> list[int]:
    out: list[int] = []
    first = True
    prev = 0
    for x in xs:
        if not first:
            out.append(prev + x)

        prev = x
        first = False

    return out


def carried_across_nested_loops(n: int) -> int:
    t = 0
    for a in range(n):
        for b in range(n):
            if a == 0 and b == 0:
                t = 1
            else:
                t = t * 2

    return t


def fresh_each_iteration(xs: list[int]) -> list[int]:
    out: list[int] = []
    for x in xs:
        if x > 1:
            y = x * 10
        else:
            y = x

        out.append(y)

    return out


def independent_reuses(a: list[Node], b: list[Node]) -> str:
    out = ""
    for item in a:
        out += item.name

    for item in b:
        out += item.name.upper()

    if len(a) > 1:
        tmp = a[0].name
        out += tmp

    if len(b) > 0:
        tmp = b[0].name
        out += tmp

    return out


def del_then_rebind(flag: bool) -> int:
    x = 1
    del x
    if flag:
        x = 2
    else:
        x = 3

    return x


def captured_after_branches(flag: bool) -> int:
    if flag:
        base = 10
    else:
        base = 20

    def add(k: int) -> int:
        return base + k

    return add(1)


def generator_with_branch_local(flag: bool) -> Iterator[int]:
    if flag:
        start = 1
    else:
        start = 5

    for k in range(3):
        yield start + k


class Opener:
    log: list[str]

    def __init__(self, log: list[str]) -> None:
        self.log = log

    def __enter__(self) -> Opener:
        self.log.append("enter")
        return self

    def __exit__(self, t: object | None, v: object | None, tb: object | None) -> bool:
        self.log.append("exit")
        return False


def with_body_local_after(log: list[str]) -> str:
    inside = 0
    with Opener(log) as o:
        inside = len(o.log)

    return str(inside) + ":" + str(len(log))


class Labelled:
    label: str
    size: int

    def __init__(self, flag: bool, size: int) -> None:
        self.size = size
        self.label = ""
        if flag:
            prefix = "big"
        else:
            prefix = "small"

        self.label = prefix + str(size)


def nested_def_branch_local(k: int) -> int:
    def inner(v: int) -> int:
        if v > 0:
            r = v * 2
        else:
            r = -v

        r += 1
        return r

    return inner(k)


def test_if_else_self_reference() -> None:
    assert if_else_self_reference(True) == 10.0
    assert if_else_self_reference(False) == 30.0


def test_if_else_reference_local() -> None:
    assert if_else_reference_local(True) == "a!"
    assert if_else_reference_local(False) == "b!"


def test_elif_chain() -> None:
    assert elif_chain(0) == "zero?"
    assert elif_chain(1) == "one?"
    assert elif_chain(7) == "many?"


def test_nested_if() -> None:
    assert nested_if(True, True) == 10
    assert nested_if(True, False) == 20
    assert nested_if(False, True) == 30


def test_try_except_both() -> None:
    assert try_except_both("12") == 12
    assert try_except_both("zz") == -1


def test_try_except_finally() -> None:
    assert try_except_finally("x") == "p:x!"


def test_list_target_after_loop() -> None:
    assert list_target_after_loop([4, 5, 6]) == 6


def test_range_target_after_loop() -> None:
    assert range_target_after_loop(5) == 4


def test_destructured_targets_after_loop() -> None:
    assert destructured_targets_after_loop([(1, "a"), (2, "b")]) == "2b"


def test_generator_target_after_loop() -> None:
    assert generator_target_after_loop(3) == 1


def test_loop_body_local_after_loop() -> None:
    assert loop_body_local_after_loop(4) == 9


def test_break_value_after_loop() -> None:
    assert break_value_after_loop(["a", "b", "c"], "b") == 1
    assert break_value_after_loop(["a", "b", "c"], "z") == -1


def test_carried_across_iterations() -> None:
    assert carried_across_iterations(4) == 6
    assert carried_across_iterations(1) == 0


def test_previous_item() -> None:
    assert previous_item([1, 2, 3, 4]) == [3, 5, 7]


def test_carried_across_nested_loops() -> None:
    assert carried_across_nested_loops(3) == 256


def test_fresh_each_iteration() -> None:
    assert fresh_each_iteration([1, 2, 3]) == [1, 20, 30]


def test_independent_reuses() -> None:
    assert independent_reuses([Node("a"), Node("b")], [Node("c")]) == "abCac"


def test_del_then_rebind() -> None:
    assert del_then_rebind(True) == 2
    assert del_then_rebind(False) == 3


def test_captured_after_branches() -> None:
    assert captured_after_branches(True) == 11
    assert captured_after_branches(False) == 21


def test_generator_with_branch_local() -> None:
    low: list[int] = list(generator_with_branch_local(True))
    high: list[int] = list(generator_with_branch_local(False))
    assert low == [1, 2, 3]
    assert high == [5, 6, 7]


def test_with_body_local_after() -> None:
    log: list[str] = []
    assert with_body_local_after(log) == "1:2"


def test_constructor_branch_local() -> None:
    assert Labelled(True, 3).label == "big3"
    assert Labelled(False, 1).label == "small1"


def test_nested_def_branch_local() -> None:
    assert nested_def_branch_local(3) == 7
    assert nested_def_branch_local(-4) == 5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_if_else_self_reference, test_if_else_self_reference.__name__)
    registry.add_test_method(test_if_else_reference_local, test_if_else_reference_local.__name__)
    registry.add_test_method(test_elif_chain, test_elif_chain.__name__)
    registry.add_test_method(test_nested_if, test_nested_if.__name__)
    registry.add_test_method(test_try_except_both, test_try_except_both.__name__)
    registry.add_test_method(test_try_except_finally, test_try_except_finally.__name__)
    registry.add_test_method(test_list_target_after_loop, test_list_target_after_loop.__name__)
    registry.add_test_method(test_range_target_after_loop, test_range_target_after_loop.__name__)
    registry.add_test_method(test_destructured_targets_after_loop, test_destructured_targets_after_loop.__name__)
    registry.add_test_method(test_generator_target_after_loop, test_generator_target_after_loop.__name__)
    registry.add_test_method(test_loop_body_local_after_loop, test_loop_body_local_after_loop.__name__)
    registry.add_test_method(test_break_value_after_loop, test_break_value_after_loop.__name__)
    registry.add_test_method(test_carried_across_iterations, test_carried_across_iterations.__name__)
    registry.add_test_method(test_previous_item, test_previous_item.__name__)
    registry.add_test_method(test_carried_across_nested_loops, test_carried_across_nested_loops.__name__)
    registry.add_test_method(test_fresh_each_iteration, test_fresh_each_iteration.__name__)
    registry.add_test_method(test_independent_reuses, test_independent_reuses.__name__)
    registry.add_test_method(test_del_then_rebind, test_del_then_rebind.__name__)
    registry.add_test_method(test_captured_after_branches, test_captured_after_branches.__name__)
    registry.add_test_method(test_generator_with_branch_local, test_generator_with_branch_local.__name__)
    registry.add_test_method(test_with_body_local_after, test_with_body_local_after.__name__)
    registry.add_test_method(test_constructor_branch_local, test_constructor_branch_local.__name__)
    registry.add_test_method(test_nested_def_branch_local, test_nested_def_branch_local.__name__)
