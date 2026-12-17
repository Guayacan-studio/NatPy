# natpy-test: kind=error expect=error
# summary: @__inline__ defines a function in the module's header, so a memoized function, a generator, a user-decorated
#          function, an abstract method, an enum member and a value type's __init__ and __del__ are compile errors instead of
#          a build that fails at link time (an @overload-ed or union-parameter function is inline per signature:
#          tests/cases/branch_hints.py)
# expect-error: 'cached' cannot be @__inline__: an @lru_cache function keeps its cache in the .cpp
# expect-error: 'pairs' cannot be @__inline__: a generator is a coroutine whose frame the .cpp owns
# expect-error: method 'Shape.area' cannot be @__inline__: an abstract method has no body
# expect-error: method 'Cell.__init__' cannot be @__inline__: a value type's __init__ and __del__ are its constructor and destructor
# expect-error: method 'Cell.__del__' cannot be @__inline__: a value type's __init__ and __del__ are its constructor and destructor
# expect-error: 'wrapped' cannot be @__inline__: a user decorator wraps it
# expect-error: method 'Shade.shout' cannot be @__inline__: an enum member is emitted by the enum's own struct
from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum
from functools import wraps
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Iterator

from natpy import __inline__, value_type


@__inline__
@lru_cache(maxsize=None)
def cached(x: int) -> int:
    return x * 2


@__inline__
def pairs(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


class Shape(ABC):
    @__inline__
    @abstractmethod
    def area(self) -> int: ...


@value_type
@dataclass(frozen=True, init=False)
class Cell:
    v: int

    @__inline__
    def __init__(self, v: int) -> None:
        object.__setattr__(self, "v", v)

    @__inline__
    def __del__(self) -> None:
        pass


def noop[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)
    return wrapper


@__inline__
@noop
def wrapped(x: int) -> int:
    return x


class Shade(Enum):
    RED = 1

    @__inline__
    def shout(self) -> int:
        return 1


def __main__() -> int:
    return cached(1)
