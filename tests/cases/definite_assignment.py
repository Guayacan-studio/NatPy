# natpy-test: kind=case expect=run
# summary: every local read is definitely assigned on every path (pyright-style flow analysis) -- both `if` arms, `while True` + `break`, try/except arms that all bind, `for`/`else`, first-operand walrus and `and`-chain true branches, names bound in `else` and `finally` (the read after the statement is fine), `del` then rebind, `raise`/`return` arms, nested-def parameters and comprehension targets
# exercises: 03-semantics/control-flow.md
from __future__ import annotations

from test_registry import ITestRegistry


def compute(n: int) -> int:
    if n < 0:
        raise ValueError("negative")
    return n * 2


def both_arms(c: bool) -> int:
    if c:
        a = 1
    else:
        a = 2
    return a


def while_true_break(n: int) -> int:
    i = 0
    while True:
        v = i * 10
        i += 1
        if i >= n:
            break
    return v


def try_except_both_bind(n: int) -> int:
    try:
        t = compute(n)
    except ValueError:
        t = -1
    return t


def try_except_else_binds(n: int) -> int:
    try:
        r = compute(n)
    except ValueError:
        return -1
    else:
        s = r + 1
    return s + r


def for_else_break(xs: list[int]) -> int:
    for x in xs:
        if x > 1:
            found = x
            break
    else:
        found = -1
    return found


def first_operand_walrus(n: int) -> int:
    if (w := compute(n)) > 3 and w < 100:
        return w
    return w + 1


def and_chain_true_branch(n: int) -> int:
    if (a := compute(n)) > 0 and (b := compute(n + 1)) > 0:
        return a + b
    return 0


def or_chain_false_branch(n: int) -> int:
    if (a := compute(n)) > 100 or (b := compute(n + 1)) > 100:
        return 0
    return a + b


def finally_binds_after(flag: bool) -> int:
    try:
        a = compute(3)
    finally:
        c = 5
    return a + c


def finally_raises_c_bound_after(flag: bool) -> int:
    try:
        a = 1
    finally:
        if flag:
            raise ValueError("from finally")
        c = 2
    return a + c


def del_then_rebind(flag: bool) -> int:
    x = 1
    del x
    if flag:
        x = 2
    else:
        x = 3
    return x


def raise_arm(c: bool) -> int:
    if c:
        y = 1
    else:
        raise ValueError("no")
    return y


def return_arm(c: bool) -> int:
    if c:
        y = 7
    else:
        return -1
    return y


def assert_false_arm(c: bool) -> int:
    if c:
        q = 4
    else:
        assert False, "unreachable"
    return q


def nested_def_and_comprehension(n: int) -> int:
    def inner(p: int) -> int:
        local = p + 1
        return local * 2

    squares: list[int] = [i * i for i in range(n)]
    base = inner(n)
    return base + sum(squares)


def loop_body_binds_before_use(xs: list[int]) -> int:
    total = 0
    for x in xs:
        sq = x * x
        total += sq
        if sq > 50:
            continue
        total += 1
    return total


def try_in_loop_with_jumps(xs: list[int]) -> int:
    out = 0
    for x in xs:
        try:
            v = compute(x)
        except ValueError:
            continue
        finally:
            out += 1
        if v > 10:
            break
        out += v
    return out


def return_through_finally(n: int) -> int:
    try:
        v = compute(n)
        return v
    finally:
        done = 1
        n += done


def handler_binds_exception(n: int) -> str:
    try:
        compute(n)
    except ValueError as e:
        msg = str(e)
    else:
        msg = "fine"
    return msg


def nested_try_binds(n: int) -> int:
    try:
        try:
            a = compute(n)
        finally:
            b = 1
    except ValueError:
        a = 0
        b = 2
    return a + b


def annotation_then_assign_all_paths(c: bool) -> int:
    z: int
    if c:
        z = 1
    else:
        z = 2
    return z


def while_else_binds(n: int) -> int:
    i = 0
    while i < n:
        i += 1
    else:
        done = i * 2
    return done


def test_both_arms() -> None:
    assert both_arms(True) == 1
    assert both_arms(False) == 2


def test_while_true_break() -> None:
    assert while_true_break(3) == 20


def test_try_except_arms() -> None:
    assert try_except_both_bind(4) == 8
    assert try_except_both_bind(-4) == -1
    assert try_except_else_binds(2) == 9
    assert try_except_else_binds(-2) == -1


def test_for_else_break() -> None:
    assert for_else_break([0, 1, 5, 9]) == 5
    assert for_else_break([0, 1]) == -1


def test_walrus_shapes() -> None:
    assert first_operand_walrus(2) == 4
    assert first_operand_walrus(1) == 3
    assert and_chain_true_branch(2) == 10
    assert and_chain_true_branch(0) == 0
    assert or_chain_false_branch(1) == 6


def test_finally_shapes() -> None:
    assert finally_binds_after(False) == 11
    assert finally_raises_c_bound_after(False) == 3
    raised = False
    try:
        finally_raises_c_bound_after(True)
    except ValueError:
        raised = True
    assert raised


def test_del_rebind_and_arms() -> None:
    assert del_then_rebind(True) == 2
    assert del_then_rebind(False) == 3
    assert raise_arm(True) == 1
    assert return_arm(True) == 7
    assert return_arm(False) == -1
    assert assert_false_arm(True) == 4


def test_nested_scopes() -> None:
    assert nested_def_and_comprehension(3) == 8 + 5


def test_loops_and_jumps() -> None:
    assert loop_body_binds_before_use([1, 2, 8]) == 1 + 1 + 4 + 1 + 64
    assert try_in_loop_with_jumps([1, -1, 2, 9]) == 10
    assert return_through_finally(3) == 6


def test_handlers_and_nesting() -> None:
    assert handler_binds_exception(1) == "fine"
    assert handler_binds_exception(-1) == "negative"
    assert nested_try_binds(2) == 5
    assert nested_try_binds(-2) == 2
    assert annotation_then_assign_all_paths(True) == 1
    assert while_else_binds(3) == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_both_arms, test_both_arms.__name__)
    registry.add_test_method(test_while_true_break, test_while_true_break.__name__)
    registry.add_test_method(test_try_except_arms, test_try_except_arms.__name__)
    registry.add_test_method(test_for_else_break, test_for_else_break.__name__)
    registry.add_test_method(test_walrus_shapes, test_walrus_shapes.__name__)
    registry.add_test_method(test_finally_shapes, test_finally_shapes.__name__)
    registry.add_test_method(test_del_rebind_and_arms, test_del_rebind_and_arms.__name__)
    registry.add_test_method(test_nested_scopes, test_nested_scopes.__name__)
    registry.add_test_method(test_loops_and_jumps, test_loops_and_jumps.__name__)
    registry.add_test_method(test_handlers_and_nesting, test_handlers_and_nesting.__name__)
