# natpy-test: kind=case expect=run
# summary: decorator wrappers that keep the result, use it twice, return another call's or assign it again; __doc__ of
#   functions with and without a docstring; lru_cache methods; hoisted defaults and keyword-only parameters
#   read by a value type's constructor
# exercises: 03-semantics/function-decorators.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache, wraps
from natpy import value_type
from test_registry import ITestRegistry
LOG: list[str] = []


def later[**P, R](func: Callable[P, R]) -> Callable[P, R]:

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        r = func(*args, **kwargs)
        LOG.append(f"{func.__name__}|{func.__doc__ == 'Doc.'}|{func.__module__ != ''}")
        return r
    return wrapper


def other[**P, R](func: Callable[P, R]) -> Callable[P, R]:

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        q = func(*args, **kwargs)
        r = func(*args, **kwargs)
        return q
    return wrapper


def cond[**P, R](func: Callable[P, R]) -> Callable[P, R]:

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        r = func(*args, **kwargs)
        if len(LOG) > 100:
            return func(*args, **kwargs)
        return r
    return wrapper


def once[**P, R](func: Callable[P, R]) -> Callable[P, R]:

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        r = func(*args, **kwargs)
        r = func(*args, **kwargs)
        return r
    return wrapper


@later
def documented(a: int) -> int:
    """Doc."""
    return a


@later
def plain_return(a: int) -> int:
    return a


@later
def number_first(a: int) -> int:
    1
    return a


@later
def calls(a: int) -> int:
    LOG.append("in")
    return a + 1


@other
def twice(a: int, *, k: int = 2) -> int:
    LOG.append(f"t{a}{k}")
    return a * k


@cond
def three(a: int, b: str = "z") -> str:
    return b * a


@once
def once_more(n: int) -> int:
    LOG.append("m")
    return n


class Base[T]:
    x: T

    def __init__(self, x: T) -> None:
        self.x = x

    def calc(self, n: int) -> int:
        return n


class Plain:
    @lru_cache
    def calc(self, n: int) -> int:
        LOG.append("plain")
        return n * 3


def first[T](x: T, acc: list[T] = []) -> int:
    acc.append(x)
    return len(acc)


@value_type
class Init:
    n: int
    m: int

    def __init__(self, box: Box, xs: list[int] = [1, 2], *, k: int = 3) -> None:
        self.n = len(xs) + k
        box.v = self.n
        self.m = box.v


class Box:
    v: int

    def __init__(self) -> None:
        self.v = 0


def test_decorators() -> None:
    assert plain_return(1) == 1
    assert number_first(2) == 2
    assert documented(1) == 1
    assert calls(2) == 3
    assert twice(3) == 6
    assert twice(3, k=4) == 12
    assert three(2) == "zz"
    assert three(2, "y") == "yy"
    assert once_more(5) == 5
    assert str(LOG) == "['plain_return|False|True', 'number_first|False|True', 'documented|True|True', 'in', 'calls|False|True', 't32', 't32', 't34', 't34', 'm', 'm']"
    LOG.clear()
    assert Base("a").calc(2) == 2
    assert Plain().calc(1) == 3
    assert str(LOG) == "['plain']"
    assert first(1) == 1
    assert first(1) == 2
    bx = Box()
    assert Init(bx).m == 5
    assert Init(bx, [1]).m == 4
    assert Init(bx, [], k=9).n == 9
    assert bx.v == 9


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_decorators, test_decorators.__name__)
