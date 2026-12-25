# The bodies of decorators' wrappers, which are templates of any signature: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from functools import wraps
from typing import Callable, ClassVar, Final


class C:
    kind: ClassVar[int] = 1
    x: int
    items: list[int]

    def __init__(self, x: int = 0) -> None:
        self.x = x
        self.items: list[int] = []

    def m(self, a: int = 1) -> int:
        return self.x + a

    @property
    def p(self) -> int:
        return self.x

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


def loops[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        for i in [1, 2]:
            print(i)

        def inner(a: int) -> int:
            a: int = 3
            b: int = 1
            return a + b

        inner(1)
        limit: Final = 2
        print(limit)
        print(func.__name__, func.__doc__, func.__qualname__, func.__module__)
        print(C().x)
        return func(*args, **kwargs)

    return wrapper


@loops
def looped(a: int) -> int:
    return a


def yields[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        yield from ()  # ERR a decorator's wrapper cannot be a generator: it returns what the function it wraps does
        return func(*args, **kwargs)

    return wrapper


@yields
def yielded(a: int) -> int:
    return a


def __main__() -> int:
    return 0
