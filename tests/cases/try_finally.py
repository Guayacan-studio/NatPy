# natpy-test: kind=case expect=run
# summary: `try`/`finally` runs its block on every exit -- normal completion, handled and unhandled exceptions (also from a handler or the else clause), and `return`/`break`/`continue` leaving the protected region through one or two nested finallys; a raise in the finally replaces the in-flight exception, a bare `raise` in a finally re-raises it, a returned value is evaluated before the finally runs, and decorator wrappers may return through a finally
# exercises: 02-runtime-library/exceptions.md, 03-semantics/control-flow.md, 03-semantics/function-decorators.md
from __future__ import annotations

from typing import Callable, Iterator
from functools import wraps

from natpy import value_type
from test_registry import ITestRegistry


LOG: list[str] = []


class Boom(Exception):
    pass


class Bang(Exception):
    pass


@value_type
class Point:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y


class Box:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


# ---- normal / exceptional exit ----

def fin_normal() -> int:
    n = 0
    try:
        n = 1
    finally:
        LOG.append("fin_normal")
        n += 10
    return n


def fin_unhandled(fail: bool) -> None:
    try:
        if fail:
            raise Boom("boom")
        LOG.append("body_ok")
    finally:
        LOG.append("fin_unhandled")


def caller_catches(fail: bool) -> str:
    try:
        fin_unhandled(fail)
    except Boom:
        return "caught"
    return "clean"


def try_except_finally(kind: int) -> str:
    out = ""
    try:
        if kind == 1:
            raise Boom("b")
        if kind == 2:
            raise Bang("g")
        out += "body;"
    except Boom:
        out += "handled;"
    finally:
        out += "fin;"
    return out


def try_except_else_finally(fail: bool) -> str:
    out = ""
    try:
        if fail:
            raise Boom("b")
        out += "body;"
    except Boom:
        out += "handled;"
    else:
        out += "else;"
    finally:
        out += "fin;"
    return out


def raise_from_handler() -> None:
    try:
        raise Boom("first")
    except Boom:
        raise Bang("from handler")
    finally:
        LOG.append("fin_after_handler_raise")


def raise_from_else() -> None:
    try:
        LOG.append("body")
    except Boom:
        LOG.append("handler")
    else:
        raise Bang("from else")
    finally:
        LOG.append("fin_after_else_raise")


def raise_in_finally_replaces() -> str:
    try:
        try:
            raise Boom("original")
        finally:
            raise Bang("replacement")
    except Boom:
        return "boom"
    except Bang:
        return "bang"
    return "none"


# ---- bare raise ----

def bare_raise_in_finally_exceptional() -> str:
    try:
        try:
            raise Boom("orig")
        finally:
            LOG.append("inner_fin")
            raise
    except Boom:
        return "boom"
    return "none"


def bare_raise_in_finally_inside_handler() -> str:
    try:
        raise Boom("orig")
    except Boom:
        try:
            LOG.append("inner_body")
        finally:
            raise
    return "unreachable"


def bare_raise_in_finally_normal_exit() -> str:
    try:
        try:
            LOG.append("body")
        finally:
            raise
    except RuntimeError:
        return "no active exception"
    return "none"


def call_bare_in_handler() -> str:
    try:
        bare_raise_in_finally_inside_handler()
    except Boom:
        return "boom"
    return "none"


# ---- return ----

def return_through_one() -> int:
    try:
        return 1
    finally:
        LOG.append("fin_one")


def return_through_two() -> int:
    try:
        try:
            return 2
        finally:
            LOG.append("inner")
    finally:
        LOG.append("outer")


def return_from_handler() -> str:
    try:
        raise Boom("b")
    except Boom:
        return "from_handler"
    finally:
        LOG.append("fin_handler_return")


def return_from_else() -> str:
    try:
        LOG.append("body")
    except Boom:
        return "handler"
    else:
        return "from_else"
    finally:
        LOG.append("fin_else_return")


def return_value_evaluated_first() -> int:
    n = 5
    try:
        return n
    finally:
        n = 99
        LOG.append("n=" + str(n))


def return_value_call_evaluated_first() -> str:
    try:
        return trace("ret")
    finally:
        LOG.append("fin_after_call")


def trace(s: str) -> str:
    LOG.append("trace:" + s)
    return s


def return_void(flag: bool) -> None:
    try:
        if flag:
            return
        LOG.append("not_returned")
    finally:
        LOG.append("fin_void")
    LOG.append("after")


def return_value_type() -> Point:
    p = Point(1, 2)
    try:
        return p
    finally:
        p = Point(9, 9)
        LOG.append("p=" + str(p.x))


def return_ref_type() -> Box:
    b = Box(3)
    try:
        return b
    finally:
        b.n = 30
        b = Box(0)


def return_nullable(flag: bool) -> int | None:
    try:
        if flag:
            return None
        return 7
    finally:
        LOG.append("fin_nullable")


def return_tuple() -> tuple[int, str]:
    t = (1, "a")
    try:
        return t
    finally:
        t = (2, "b")


def read_locals_in_finally(x: int, p: Point, b: Box, m: int | None, t: tuple[int, str]) -> str:
    try:
        raise Boom("x")
    except Boom:
        pass
    finally:
        LOG.append(str(x) + str(p.y) + str(b.n) + str(m) + t[1])
    return "done"


def loop_return(items: list[int]) -> int:
    for v in items:
        try:
            if v > 2:
                return v
        finally:
            LOG.append("it" + str(v))
    return -1


# ---- break / continue ----

def break_through_one() -> int:
    n = 0
    for i in range(10):
        try:
            if i == 3:
                break
            n += 1
        finally:
            LOG.append("b" + str(i))
    return n


def break_through_two() -> int:
    n = 0
    for i in range(10):
        try:
            try:
                if i == 2:
                    break
                n += 1
            finally:
                LOG.append("in" + str(i))
        finally:
            LOG.append("out" + str(i))
    return n


def continue_through_one() -> int:
    n = 0
    for i in range(4):
        try:
            if i % 2 == 0:
                continue
            n += i
        finally:
            LOG.append("c" + str(i))
    return n


def continue_every_iteration() -> int:
    n = 0
    i = 0
    while i < 3:
        i += 1
        try:
            n += i
            continue
        finally:
            LOG.append("w" + str(i))
    return n


def continue_through_two() -> int:
    n = 0
    for i in range(3):
        try:
            try:
                if i == 1:
                    continue
                n += 1
            finally:
                LOG.append("ci" + str(i))
        finally:
            LOG.append("co" + str(i))
    return n


def loop_else_with_break(stop: int) -> str:
    res = ""
    for i in range(3):
        try:
            if i == stop:
                break
        finally:
            LOG.append("le" + str(i))
    else:
        res = "else"
    return res + "!"


def break_from_handler() -> int:
    n = 0
    for i in range(5):
        try:
            raise Boom("b")
        except Boom:
            n += 1
            if i == 1:
                break
        finally:
            LOG.append("bh" + str(i))
    return n


def inner_loop_break_stays_inside() -> int:
    n = 0
    try:
        for i in range(5):
            if i == 2:
                break
            n += 1
    finally:
        LOG.append("fin_inner_loop")
    return n


def loop_in_finally() -> int:
    n = 0
    try:
        n = 1
    finally:
        for i in range(5):
            if i == 3:
                break
            n += 10
    return n


def outer_loop_break_through_inner_loop_finally() -> int:
    n = 0
    for i in range(3):
        for j in range(3):
            try:
                if j == 1:
                    break
                n += 1
            finally:
                LOG.append("ij" + str(i) + str(j))
    return n


# ---- locals bound in / around finally ----

def finally_bound_local() -> int:
    try:
        LOG.append("body")
    finally:
        c = 5
        LOG.append("bound")
    return c


def valid_example_finally_raises() -> str:
    b = 0
    try:
        b = 1
    finally:
        b += 1
        c = 3
        if b == 2:
            raise Bang("from finally")
    return "unreachable" + str(c)


def try_finally_nested_in_handler() -> str:
    out = ""
    try:
        raise Boom("b")
    except Boom:
        try:
            out += "in;"
        finally:
            out += "fin;"
    return out


# ---- methods and decorators ----

class Worker:
    calls: int

    def __init__(self) -> None:
        self.calls = 0

    def run(self, n: int) -> int:
        try:
            self.calls += 1
            return n * 2
        finally:
            self.calls += 10

    def stop(self) -> None:
        try:
            return
        finally:
            self.calls += 100


def guarded[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        finally:
            LOG.append("wrapper_fin")
    return wrapper


def guarded_store[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            result = func(*args, **kwargs)
            return result
        finally:
            LOG.append("store_fin")
    return wrapper


@guarded
def add(a: int, b: int) -> int:
    return a + b


@guarded
def note(s: str) -> None:
    LOG.append("note:" + s)


@guarded_store
def mul(a: int, b: int) -> int:
    return a * b


def nested_def_with_finally() -> int:
    def inner(n: int) -> int:
        try:
            return n + 1
        finally:
            LOG.append("inner_def_fin")

    try:
        return inner(1) + 10
    finally:
        LOG.append("outer_fin")


# ---- generators (non-suspended paths) ----

def gen_return_through_finally(n: int) -> Iterator[int]:
    try:
        for i in range(n):
            if i == 2:
                return
            yield i
    finally:
        LOG.append("gen_fin")


def gen_break_through_finally(n: int) -> Iterator[int]:
    for i in range(n):
        try:
            if i == 2:
                break
            yield i
        finally:
            LOG.append("gen_b" + str(i))


# ---- tests ----

def test_normal_and_exceptional() -> None:
    LOG.clear()
    assert fin_normal() == 11
    assert LOG == ["fin_normal"]
    LOG.clear()
    assert caller_catches(False) == "clean"
    assert caller_catches(True) == "caught"
    assert LOG == ["body_ok", "fin_unhandled", "fin_unhandled"]
    assert try_except_finally(0) == "body;fin;"
    assert try_except_finally(1) == "handled;fin;"
    LOG.clear()
    got = ""
    try:
        try_except_finally(2)
    except Bang:
        got = "bang"
    assert got == "bang"
    assert try_except_else_finally(False) == "body;else;fin;"
    assert try_except_else_finally(True) == "handled;fin;"


def test_raise_in_clauses() -> None:
    LOG.clear()
    got = ""
    try:
        raise_from_handler()
    except Bang:
        got = "bang"
    assert got == "bang"
    assert LOG == ["fin_after_handler_raise"]
    LOG.clear()
    got = ""
    try:
        raise_from_else()
    except Bang:
        got = "bang"
    assert got == "bang"
    assert LOG == ["body", "fin_after_else_raise"]
    assert raise_in_finally_replaces() == "bang"


def test_bare_raise() -> None:
    LOG.clear()
    assert bare_raise_in_finally_exceptional() == "boom"
    assert LOG == ["inner_fin"]
    assert call_bare_in_handler() == "boom"
    assert bare_raise_in_finally_normal_exit() == "no active exception"


def test_return_through_finally() -> None:
    LOG.clear()
    assert return_through_one() == 1
    assert LOG == ["fin_one"]
    LOG.clear()
    assert return_through_two() == 2
    assert LOG == ["inner", "outer"]
    LOG.clear()
    assert return_from_handler() == "from_handler"
    assert LOG == ["fin_handler_return"]
    LOG.clear()
    assert return_from_else() == "from_else"
    assert LOG == ["body", "fin_else_return"]
    LOG.clear()
    assert loop_return([1, 2, 3, 4]) == 3
    assert LOG == ["it1", "it2", "it3"]
    assert loop_return([1]) == -1


def test_return_value_evaluated_first() -> None:
    LOG.clear()
    assert return_value_evaluated_first() == 5
    assert LOG == ["n=99"]
    LOG.clear()
    assert return_value_call_evaluated_first() == "ret"
    assert LOG == ["trace:ret", "fin_after_call"]
    LOG.clear()
    p = return_value_type()
    assert p.x == 1 and p.y == 2
    assert LOG == ["p=9"]
    assert return_ref_type().n == 30
    t = return_tuple()
    assert t[0] == 1 and t[1] == "a"
    LOG.clear()
    assert return_nullable(False) == 7
    assert return_nullable(True) is None
    assert LOG == ["fin_nullable", "fin_nullable"]


def test_void_and_locals() -> None:
    LOG.clear()
    return_void(True)
    assert LOG == ["fin_void"]
    LOG.clear()
    return_void(False)
    assert LOG == ["not_returned", "fin_void", "after"]
    LOG.clear()
    assert read_locals_in_finally(1, Point(2, 3), Box(4), 5, (6, "z")) == "done"
    assert LOG == ["1345z"]
    LOG.clear()
    assert read_locals_in_finally(1, Point(2, 3), Box(4), None, (6, "z")) == "done"
    assert LOG == ["134Nonez"]


def test_break_continue() -> None:
    LOG.clear()
    assert break_through_one() == 3
    assert LOG == ["b0", "b1", "b2", "b3"]
    LOG.clear()
    assert break_through_two() == 2
    assert LOG == ["in0", "out0", "in1", "out1", "in2", "out2"]
    LOG.clear()
    assert continue_through_one() == 4
    assert LOG == ["c0", "c1", "c2", "c3"]
    LOG.clear()
    assert continue_every_iteration() == 6
    assert LOG == ["w1", "w2", "w3"]
    LOG.clear()
    assert continue_through_two() == 2
    assert LOG == ["ci0", "co0", "ci1", "co1", "ci2", "co2"]
    LOG.clear()
    assert break_from_handler() == 2
    assert LOG == ["bh0", "bh1"]
    LOG.clear()
    assert outer_loop_break_through_inner_loop_finally() == 3
    assert LOG == ["ij00", "ij01", "ij10", "ij11", "ij20", "ij21"]


def test_loop_else_and_inner_loops() -> None:
    LOG.clear()
    assert loop_else_with_break(1) == "!"
    assert LOG == ["le0", "le1"]
    LOG.clear()
    assert loop_else_with_break(9) == "else!"
    assert LOG == ["le0", "le1", "le2"]
    LOG.clear()
    assert inner_loop_break_stays_inside() == 2
    assert LOG == ["fin_inner_loop"]
    assert loop_in_finally() == 31


def test_finally_bound_locals() -> None:
    LOG.clear()
    assert finally_bound_local() == 5
    assert LOG == ["body", "bound"]
    got = ""
    try:
        valid_example_finally_raises()
    except Bang:
        got = "bang"
    assert got == "bang"
    assert try_finally_nested_in_handler() == "in;fin;"


def test_methods_and_decorators() -> None:
    w = Worker()
    assert w.run(4) == 8
    assert w.calls == 11
    w.stop()
    assert w.calls == 111
    LOG.clear()
    assert add(2, 3) == 5
    note("x")
    assert mul(3, 4) == 12
    assert LOG == ["wrapper_fin", "note:x", "wrapper_fin", "store_fin"]
    LOG.clear()
    assert nested_def_with_finally() == 12
    assert LOG == ["inner_def_fin", "outer_fin"]


def test_generators() -> None:
    LOG.clear()
    got: list[int] = []
    for v in gen_return_through_finally(5):
        got.append(v)
    assert got == [0, 1]
    assert LOG == ["gen_fin"]
    LOG.clear()
    got = []
    for v in gen_break_through_finally(5):
        got.append(v)
    assert got == [0, 1]
    assert LOG == ["gen_b0", "gen_b1", "gen_b2"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_normal_and_exceptional, test_normal_and_exceptional.__name__)
    registry.add_test_method(test_raise_in_clauses, test_raise_in_clauses.__name__)
    registry.add_test_method(test_bare_raise, test_bare_raise.__name__)
    registry.add_test_method(test_return_through_finally, test_return_through_finally.__name__)
    registry.add_test_method(test_return_value_evaluated_first, test_return_value_evaluated_first.__name__)
    registry.add_test_method(test_void_and_locals, test_void_and_locals.__name__)
    registry.add_test_method(test_break_continue, test_break_continue.__name__)
    registry.add_test_method(test_loop_else_and_inner_loops, test_loop_else_and_inner_loops.__name__)
    registry.add_test_method(test_finally_bound_locals, test_finally_bound_locals.__name__)
    registry.add_test_method(test_methods_and_decorators, test_methods_and_decorators.__name__)
    registry.add_test_method(test_generators, test_generators.__name__)
