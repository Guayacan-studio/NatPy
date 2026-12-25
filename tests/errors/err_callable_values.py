# natpy-test: kind=error expect=error
# summary: functions that have no value of their own type
# expect-error: the operands of 'or' are callables of different signatures ('Callable[[int], int]' and 'Callable[[str], int]') with no common Callable type: wrap one in a lambda
# expect-error: 'identity' is generic, overloaded or a generator function, so 'c' gets no type from it: annotate it with a 'Callable[...]' first
# expect-error: 'keyword' has the keyword-only parameter 'y' with no default, so it cannot be passed as a 'Callable[[int], int]'
# expect-error: no signature of 'm' matches Callable[[...], int]; available: (int) -> int, (str) -> int
# expect-error: 'm' is declared with @overload and cannot be used as a value
# expect-error: a nested 'def' (function-in-function) cannot itself be a generator -- 'generator' contains a 'yield', but only top-level functions/methods can lower to Generator<T>
# expect-error: nested def 'collecting' cannot collect *args or **kwargs: it lowers to a std::function of fixed arity -- move it to module level
# expect-error: cannot spread '**' arguments into nested def 'plain'
from __future__ import annotations

from typing import Callable, Iterator, overload


def number(x: int) -> int:
    return x


def text(x: str) -> int:
    return 1


def identity[T](x: T) -> T:
    return x


def keyword(x: int, *, y: int) -> int:
    return x + y


@overload
def either(x: int) -> int: ...
@overload
def either(x: str) -> str: ...
def either(x: int | str) -> int | str:
    return x


class Holder:
    @overload
    def m(self, x: int) -> int: ...
    @overload
    def m(self, x: str) -> int: ...
    def m(self, x: int | str) -> int:
        return 1


def values(p: Callable[[int], int] | None, q: Callable[[str], int], h: Holder) -> None:
    a = p or q
    b = number or text
    c, d = identity, 1
    e: Callable[[int], int] = keyword
    f: Callable[[float], int] = h.m
    g = h.m


def closures() -> None:
    def generator() -> Iterator[int]:
        yield 1

    def collecting(**kw: int) -> int:
        return 1

    def plain(a: int) -> int:
        return a

    named: dict[str, int] = {}
    plain(**named)


def __main__() -> int:
    return 0
