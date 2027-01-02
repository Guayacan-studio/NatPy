# What an override, a second base, a protocol and a decorator say of an `async def` that does not fit (async.md §3,
# classes-inheritance.md §1b, function-decorators.md §3), and a default of None for a type parameter.
from __future__ import annotations

from abc import abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
import collections.abc
import functools
from typing import Protocol, runtime_checkable


class A:
    async def nothing(self) -> None:
        pass

    async def number(self) -> int:
        return 1

    async def items(self) -> AsyncIterator[int]:
        yield 1

    async def each[T](self, x: T) -> T:  # ERR generic method 'A.each' cannot be overridden: it is an 'async def'
        return x


class B(A):
    async def nothing(self) -> int:  # ERR 'B.nothing' overrides an async method that returns 'None' and cannot return 'int'
        return 1

    async def number(self) -> None:  # ERR 'B.number' overrides an async method that returns 'int' and cannot return 'None'
        pass

    async def items(self) -> AsyncIterator[str]:  # ERR 'B.items' overrides a method that returns 'AsyncGenerator[int]' and cannot return 'AsyncGenerator[str]' -- type parameter 'T' of '_AsyncGenerator' is invariant
        yield ""

    async def each[T](self, x: T) -> T:
        return x


class C(A):
    async def items(self) -> int:  # ERR 'C.items' overrides a method that returns 'AsyncGenerator[int]' and cannot return 'Coroutine[int]'
        return 1


class Base[T]:
    async def get(self) -> Base[T]:
        return self


class Derived[T](Base[T]):
    async def get(self) -> Derived[T]:  # ERR 'Derived.get' overrides an async method that returns 'Base[T]' and cannot return 'Derived[T]' in a generic class; declare the base's type
        return self


class One:
    def f(self) -> int:
        return 1


class Two:
    async def f(self) -> int:
        return 1


class Both(One, Two):  # ERR class 'Both' has 'f' from both 'One' and 'Two', and only one of them is an 'async def'
    pass


@runtime_checkable
class Gives(Protocol):
    async def f(self) -> int: ...


def tests(x: object) -> bool:
    return isinstance(x, Gives)


class E:
    async def __post_init__(self) -> None:  # ERR '__post_init__' cannot be an 'async def': nothing awaits it
        pass


async def wrong_class() -> Awaitable[int]:  # ERR 'wrong_class' is an async generator: declare what it returns as 'AsyncIterator[T]', T being the type of the values it yields
    yield 1


def d1[**P, R](func: Callable[P, collections.abc.Awaitable[R]]) -> Callable[P, Coroutine[object, object, R]]:  # ERR decorator 'd1' awaits what it decorates, which is not supported: annotate 'Callable[P, R]' and return the coroutine from the wrapper, or call a function that awaits it  # ERR unresolved type name 'P'  # ERR unresolved type name 'P'
    @functools.wraps(func)
    async def w(*args: P.args, **kwargs: P.kwargs) -> R:
        return await func(*args, **kwargs)
    return w


def d2[**P, R](func: Callable[P, Coroutine[object, object, R]]) -> Callable[P, Awaitable[R]]:  # ERR decorator 'd2' awaits what it decorates, which is not supported: annotate 'Callable[P, R]' and return the coroutine from the wrapper, or call a function that awaits it  # ERR unresolved type name 'P'  # ERR unresolved type name 'P'
    @functools.wraps(func)
    async def w(*args: P.args, **kwargs: P.kwargs) -> R:
        return await func(*args, **kwargs)
    return w


@d1  # ERR decorator '@d1' is not a valid user-defined decorator definition
async def g1(n: int) -> int:
    return n


@d2  # ERR decorator '@d2' is not a valid user-defined decorator definition
async def g2(n: int) -> int:
    return n


def e1[T, U = None](x: T = None, y: U = None) -> None:  # ERR parameter 'x' has type 'T', which does not hold None, and cannot default to None; write 'T | None = None' instead
    pass


def e2[T = int](x: T = None) -> None:  # ERR parameter 'x' has type 'T', which does not hold None, and cannot default to None; write 'T | None = None' instead
    pass


def e3[T = None](x: T = None) -> None:
    pass
