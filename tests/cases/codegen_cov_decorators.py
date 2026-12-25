# natpy-test: kind=case expect=run
# summary: decorated functions of every signature: two layers over a function without a result, nullable parameters and
#   results, keyword-only ones, `*args` and `**kwargs` with an item type
# exercises: 03-semantics/function-decorators.md
from __future__ import annotations

import functools
from collections.abc import Callable

from test_registry import ITestRegistry


log: list[str] = []


def traced[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        log.append(func.__name__)
        return func(*args, **kwargs)

    return wrapper


def twice[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        func(*args, **kwargs)
        return func(*args, **kwargs)

    return wrapper


class Node:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@traced
@twice
def nothing(x: int) -> None:
    log.append("x" + str(x))


@traced
def maybe(x: int, y: int = 2) -> int | None:
    return x if x > y else None


@traced
def named(x: list[int], *, key: str = "k", flag: bool = False) -> str:
    return f"{len(x)}{key}{flag}"


@twice
def onlykw(*, a: int, b: int = 3, **rest: int) -> int:
    log.append("r" + str(sum(rest.values())))
    return a * b


@traced
def spread(*xs: int, **kw: str) -> str:
    return str(sum(xs)) + ",".join(sorted(kw))


@traced
def loose(first: str, *xs: object, **kw: object) -> int:
    return len(first) + len(xs) * 10 + len(kw) * 100


@traced
def safe() -> int:
    return 5


@traced
def pick(x: Node | None) -> Node | None:
    return x


@traced
def held(x: Node, k: float | None = None, o: object | None = None) -> object | None:
    return o if k is None else x.n


def test_decorators() -> None:
    nothing(4)
    print(maybe(1), maybe(5), maybe(3, y=1))
    print(named([1]), named([1, 2], key="z"), named([], flag=True))
    print(onlykw(a=2), onlykw(a=2, b=5, c=1, d=2))
    print(spread(1, 2, a="q"), spread())
    print(loose("ab"), loose("a", 1, "b", z=2))
    q = pick(Node(3))
    print(safe(), pick(None) is None, q.n if q is not None else 0)
    print(held(Node(3)), held(Node(3), 1.5), held(Node(1), o="s"))
    print(log)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_decorators, test_decorators.__name__)
