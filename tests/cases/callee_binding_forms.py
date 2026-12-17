# natpy-test: kind=case expect=run
# summary: a call through a name bound by a comprehension variable, for target, `with ... as`, `except ... as`, lambda parameter, nested def, global or walrus is an ordinary call, never "name is not defined"
# exercises: 03-semantics/control-flow.md, sema/checker.cpp's callee name_is_bound

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


class Ctx:
    fn: Callable[[int], int]

    def __init__(self, fn: Callable[[int], int]) -> None:
        self.fn = fn

    def __enter__(self) -> Callable[[int], int]:
        return self.fn

    def __exit__(self, exc_type: object | None, exc: object | None, tb: object | None) -> bool:
        return False


class Boom(Exception):
    callback: Callable[[int], int]

    def __init__(self, callback: Callable[[int], int]) -> None:
        self.callback = callback


def inc(x: int) -> int:
    return x + 1


def dbl(x: int) -> int:
    return x * 2


handler: Callable[[int], int] = inc


def use_global() -> int:
    global handler
    handler = dbl
    return handler(5)


def test_comprehension_var() -> None:
    fns: list[Callable[[int], int]] = [inc, dbl]
    assert [f(10) for f in fns] == [11, 20]
    assert {f(1) for f in fns} == {2}
    assert sum(f(3) for f in fns) == 10


def test_for_var() -> None:
    total = 0
    for f in [inc, dbl, inc]:
        total += f(4)
    assert total == 5 + 8 + 5


def test_with_as() -> None:
    with Ctx(dbl) as f:
        assert f(21) == 42


def test_except_as() -> None:
    try:
        raise Boom(inc)
    except Boom as e:
        cb = e.callback
        assert cb(1) == 2


def test_lambda_param() -> None:
    apply_twice: Callable[[Callable[[int], int], int], int] = lambda g, v: g(g(v))
    assert apply_twice(dbl, 3) == 12


def test_nested_def() -> None:
    def helper(x: int) -> int:
        return x - 1

    assert helper(10) == 9


def test_global() -> None:
    assert use_global() == 10
    assert handler(7) == 14


def test_walrus() -> None:
    if (f := dbl)(4) == 8:
        assert f(5) == 10
    else:
        assert False


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_comprehension_var, test_comprehension_var.__name__)
    registry.add_test_method(test_for_var, test_for_var.__name__)
    registry.add_test_method(test_with_as, test_with_as.__name__)
    registry.add_test_method(test_except_as, test_except_as.__name__)
    registry.add_test_method(test_lambda_param, test_lambda_param.__name__)
    registry.add_test_method(test_nested_def, test_nested_def.__name__)
    registry.add_test_method(test_global, test_global.__name__)
    registry.add_test_method(test_walrus, test_walrus.__name__)
