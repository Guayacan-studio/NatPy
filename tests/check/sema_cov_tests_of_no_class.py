# isinstance() and comparisons whose answer no class gives, and classes whose `cls` or `super()` reaches none.
from __future__ import annotations

from array import array
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from abc import ABC, abstractmethod

from natpy import value_type


class A:
    def m(self) -> None:
        pass


class C:
    def __call__(self) -> int:
        return 1


class Held:
    always: Callable[[], int]
    items: list[C]

    def __init__(self, f: Callable[[], int]) -> None:
        self.always = f
        self.items: list[C] = []


class E(ABC):
    @abstractmethod
    def e(self) -> int: ...


class F(ABC):
    @abstractmethod
    def f(self) -> int: ...


class Sub(A):
    pass


class Runs(A):
    def __call__(self) -> int:
        return 1


class Table:
    @staticmethod
    def keys() -> Iterator[str]:
        return iter(["a"])


def functions[T](h: Held, t: T, o: object, c: C | None) -> None:
    print(isinstance(h.always, int))  # ERR isinstance() cannot tell whether a 'Callable[[], int]' is a function: bind it to a name first
    print(isinstance(t, Callable))  # ERR isinstance() cannot tell whether a 'T' is a function
    print(isinstance(o, Callable))  # ERR isinstance() cannot tell whether a 'object' is a function
    print(isinstance(nope, Callable))  # ERR name 'nope' is not defined
    print(isinstance(c, Callable))  # ERR isinstance() cannot tell whether a 'C' is a function: test it with 'is not None'
    print(isinstance(h.items[0], Callable))  # ERR isinstance() cannot tell whether a 'C' is a function: bind it to a name first


def names_that_are_variables(x: object, list: type) -> None:
    print(isinstance(x, (list, int)))  # ERR 'list' is a variable here


# A member of a union tested for a class that is no plain name is decided when it runs.
def a_member(p: str | list[int] | A) -> int:
    if isinstance(p, list[int]):
        p = "a"
    if isinstance(p, type(p)):
        p = "b"  # ERR incompatible type: 'str' is not assignable to 'A'
    return 1


def as_e(a: E) -> None:
    pass


def as_f(a: F) -> None:
    pass


def maybe_callable(a: A, a_or_none: A | None, s: Sub) -> bool:
    return isinstance(s, Callable) or isinstance(a, Callable)  # ERR isinstance() cannot tell whether a 'A' is a function: only a class derived from it defines '__call__'


def as_a(a: A) -> None:
    pass


# Only the class it was tested for.
def tested[T: A](x: T, b: bool, s: Sub) -> None:
    if isinstance(x, E):
        as_e(x)
        as_f(x)  # ERR incompatible type: 'T' is not assignable to 'F'
        as_a(x)


def views(d: dict[str, int], s: set[str], pairs: set[tuple[str, int]]) -> None:
    print(nope.keys() == s)  # ERR name 'nope' is not defined
    print(d.keys() == nope)  # ERR name 'nope' is not defined
    print(d.items() == pairs)  # ERR '==' of 'items()', which is an iterator here
    print(s != d.keys())  # ERR '!=' of 'keys()', which is an iterator here


# No view shows the items of the one as the other's, whose items may well be equal.
def other_items(a: Sequence[int], b: list[str], c: array[int], d: Mapping[str, float], e: dict[str, int], f: Iterable[A],
                g: Iterator[int], h: Sequence[float], i: set[str], j: tuple[float, ...]) -> None:
    print(a == b)  # ERR cannot compare '_Sequence[int]' and 'list[str]' with '==': their items are of different types
    print(b == c)  # ERR cannot compare 'list[str]' and 'array[int]' with '==': their items are of different types
    print(c == h)  # ERR cannot compare 'array[int]' and '_Sequence[float]' with '==': their items are of different types
    print(c == j)  # ERR cannot compare 'array[int]' and '_VarTuple[float]' with '==': their items are of different types
    print(j == c)  # ERR cannot compare '_VarTuple[float]' and 'array[int]' with '==': their items are of different types
    print(d == e)  # ERR cannot compare '_Mapping[str, float]' and 'dict[str, int]' with '==': their items are of different types
    print(b == f)  # ERR cannot compare 'list[str]' and '_Iterable[A]' with '==': their items are of different types
    print(g == i)  # ERR cannot compare '_Iterator[int]' and 'set[str]' with '==': their items are of different types
    print(a < h)  # ERR cannot compare '_Sequence[int]' and '_Sequence[float]' with '<': their items are of different types


# Nothing derives from a value type, so `cls` is always the class itself.
@value_type
class V:
    x: int

    @classmethod
    def name(cls) -> str:
        return cls.__name__  # ERR '__name__' is not supported on this expression

    @classmethod
    def twice(cls) -> str:
        return cls.name() + cls.name()


def names(v: V, t: type[V]) -> str:
    return v.name() + v.twice() + t.name()


# A default is evaluated where there is no `self`.
class Reads(A):
    def g(self, a: int = super().q) -> None:  # ERR 'super().q' names no property or method of a base class
        pass


# Each member of the union gets a copy of the body, whose nested function rebinds a name of it.
def rebinds(p: int | str) -> int:
    n = 0

    def g() -> int:  # ERR closures cannot mutate a captured outer variable  # ERR closures cannot mutate a captured outer variable
        nonlocal n
        return n

    if isinstance(p, str):
        p = 3
    return g() + p


def __main__() -> int:
    return 0
