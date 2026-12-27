# natpy-test: kind=case expect=run
# summary: decorator wrappers that store the forwarded call's result, on functions that return a value, a nullable one or
#   None: stored in branches, copied, printed, returned out of a `finally`, or followed by a bare `return`
# exercises: 03-semantics/function-decorators.md
from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from test_registry import ITestRegistry
LOG: list[str] = []


def branches[**P, R](fn: Callable[P, R]) -> Callable[P, R]:

    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        r: R
        if len(args) > 1:
            r = fn(*args, **kwargs)
        else:
            r = fn(*args, **kwargs)
        s = r
        LOG.append(f"got {r} {s}")
        return s
    return wrapper


def protected[**P, R](fn: Callable[P, R]) -> Callable[P, R]:

    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            r = fn(*args, **kwargs)
            LOG.append("in")
            return r
        finally:
            LOG.append("finally")
    return wrapper


def direct[**P, R](fn: Callable[P, R]) -> Callable[P, R]:

    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return fn(*args, **kwargs)
        finally:
            LOG.append("direct")
    return wrapper


def used[**P, R](fn: Callable[P, R]) -> Callable[P, R]:

    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        fn(*args, **kwargs)
        LOG.append(str(fn(*args, **kwargs)))
        r: R = fn(*args, **kwargs)
        LOG.append("used")
        return r
    return wrapper


def dropped[**P, R](fn: Callable[P, R]) -> Callable[P, R]:

    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        r = fn(*args, **kwargs)
        return
    return wrapper


@branches
@protected
@direct
@used
def number(x: int) -> int:
    LOG.append(f"number {x}")
    return x


@branches
@protected
@direct
@used
def nothing(x: str, y: int) -> None:
    LOG.append(f"nothing {x} {y}")


@branches
@protected
@used
def maybe(x: str) -> str | None:
    return x if x else None


@dropped
def hello(x: int) -> None:
    LOG.append(f"hello {x}")


def test_forwarding() -> None:
    assert number(3) == 3
    assert str(LOG) == "['number 3', 'number 3', '3', 'number 3', 'used', 'direct', 'in', 'finally', 'got 3 3']"
    LOG.clear()
    nothing("q", 2)
    assert str(LOG) == (
        "['nothing q 2', 'nothing q 2', 'None', 'nothing q 2', 'used', 'direct', 'in', 'finally', 'got None None']")
    LOG.clear()
    assert maybe("z") == "z" and maybe("") is None
    assert str(LOG) == "['z', 'used', 'in', 'finally', 'got z z', 'None', 'used', 'in', 'finally', 'got None None']"
    LOG.clear()
    hello(3)
    assert str(LOG) == "['hello 3']"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_forwarding, test_forwarding.__name__)
