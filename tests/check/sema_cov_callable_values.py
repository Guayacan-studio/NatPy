# Calls through `Callable` fields, locals and elements, and of values that are none: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from enum import Enum
from functools import partial
from typing import Callable


class C:
    x: int

    def __init__(self, x: int = 0) -> None:
        self.x = x

    def m(self, a: int = 1) -> int:
        return a

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


class Color(Enum):
    RED = 1
    GREEN = 2


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v

    @classmethod
    def make(cls, v: T) -> Box[T]:
        return cls(v)

    @staticmethod
    def zero() -> int:
        return 0

    def conv[U](self, u: U) -> U:
        return u


class Cbs:
    cb: Callable[[int], int]
    cbn: Callable[[int], int] | None
    cbs: list[Callable[[int], int] | None]

    def __init__(self) -> None:
        self.cb = lambda q: q
        self.cbn = None
        self.cbs = []

    type Num = int

    @property
    def pcb(self) -> Callable[[int], int]:
        return self.cb


def fn(a: int, b: str = "x") -> int:
    return a


def ident[T](a: T) -> T:
    return a


def fields_and_elements(c: Cbs, xs: list[Callable[[int], int] | None], ds: list[dict[str, Callable[[int], int]]]) -> None:
    c.cbn(1)  # ERR cannot call a possibly-None value of type 'Callable[[int], int] | None': narrow it first ('if f is not None:' or 'assert f is not None')
    c.cb(1)
    c.cb("a")  # ERR incompatible type: 'str' is not assignable to 'int'
    c.cb()  # ERR a 'Callable[[int], int]' value takes 1 argument, 0 given
    c.cb(1, 2)  # ERR a 'Callable[[int], int]' value takes 1 argument, 2 given
    c.pcb(1)
    c.pcb()  # ERR a 'Callable[[int], int]' value takes 1 argument, 0 given
    c.pcb("a")  # ERR incompatible type: 'str' is not assignable to 'int'
    Cbs().cbn(1)  # ERR cannot call a possibly-None value of type 'Callable[[int], int] | None': narrow it first ('if f is not None:' or 'assert f is not None')
    c.cbs[0](1)  # ERR calling a value that may be None: 'Callable[[int], int] | None'
    xs[0](1)  # ERR calling a value that may be None: 'Callable[[int], int] | None'
    if c.cbn is not None:
        c.cbn(1)
        c.cbn("a")  # ERR incompatible type: 'str' is not assignable to 'int'
    if xs[0] is not None:
        xs[0](1)  # ERR calling a value that may be None: 'Callable[[int], int] | None'
    c.Num(1)  # ERR 'Cbs.Num' is a type alias, which exists only at compile time: it cannot be called (in CPython a 'typing.TypeAliasType' object is not callable) -- use 'int' itself


def maybe_callable() -> Callable[[int], int] | None:
    return None


def narrowing_of_callables(c: Cbs, cbn: Callable[[int], int] | None) -> None:
    x: Callable[[int], int] | None = None
    x(1)  # ERR cannot call a possibly-None value of type 'Callable[[int], int] | None': narrow it first ('if f is not None:' or 'assert f is not None')
    x = maybe_callable()
    x(1)  # ERR cannot call a possibly-None value of type 'Callable[[int], int] | None': narrow it first ('if f is not None:' or 'assert f is not None')
    x = fn
    x(1)  # ERR cannot call a possibly-None value of type 'Callable[[int], int] | None': narrow it first ('if f is not None:' or 'assert f is not None')
    if cbn is not None:
        cbn(1)
        cbn = maybe_callable()
        cbn(1)  # ERR cannot call a possibly-None value of type 'Callable[[int], int] | None': narrow it first ('if f is not None:' or 'assert f is not None')
    c.cbn = maybe_callable()
    c.cbn(1)  # ERR cannot call a possibly-None value of type 'Callable[[int], int] | None': narrow it first ('if f is not None:' or 'assert f is not None')


def none_is_not_callable() -> None:
    n = None
    n(1)
    n.foo()
    n[0]  # ERR 'None' object is not subscriptable


class BareField:
    bare: Callable

    def __init__(self, bare: Callable) -> None:
        self.bare = bare


def bare_callable_is_not_callable(bn: Callable, xs: list[Callable], h: BareField) -> None:
    h.bare(1)  # ERR 'bare' is a field of 'BareField' of type 'Callable', not a method: 'Callable' object is not callable
    h.bare()  # ERR 'bare' is a field of 'BareField' of type 'Callable', not a method: 'Callable' object is not callable
    bn(1)  # ERR 'Callable' object is not callable
    xs[0](1)  # ERR 'Callable' object is not callable
    (bn or bn)(1)  # ERR 'Callable' object is not callable
    ident(lambda q: q)


def take_bare(b: Callable) -> int:
    return 1


def take_bare_second[T](a: T, b: Callable) -> T:
    return a


def take_optional_bare(b: Callable | None = None) -> int:
    return 1


def bare_callable_takes_nothing(c: bool) -> None:
    take_bare(fn)  # ERR incompatible type: 'Callable[[int, str], int]' is not assignable to 'Callable'
    take_bare(lambda q: q)
    take_bare(lambda: 1)  # ERR incompatible type: 'Callable[[], int]' is not assignable to 'Callable'
    take_bare(len)  # ERR 'len' is a compiler builtin with no declaration to take a reference to: it can only be passed where the expected argument type is known (a 'Callable[[T], U]' parameter or annotation) -- here, annotate the target or wrap it in a lambda, e.g. 'lambda x: len(x)'
    take_bare(C)  # ERR incompatible type: 'type[C]' is not assignable to 'Callable'
    take_bare(C(1).m)  # ERR incompatible type: 'Callable[[int], int]' is not assignable to 'Callable'
    take_bare(fn if c else fn)
    take_bare((lambda: 1) if c else (lambda: 2))  # ERR incompatible type: 'Callable[[], int]' is not assignable to 'Callable'
    take_bare(ident)  # ERR incompatible type: 'function ident' is not assignable to 'Callable'
    take_bare(Box)  # ERR incompatible type: 'type[Box]' is not assignable to 'Callable'
    take_bare(CallableObject())  # ERR incompatible type: 'CallableObject' is not assignable to 'Callable'
    take_bare_second(1, fn)  # ERR incompatible type: 'Callable[[int, str], int]' is not assignable to 'Callable'
    take_bare_second(1, lambda q: q)
    take_optional_bare(fn)  # ERR incompatible type: 'Callable[[int, str], int]' is not assignable to 'Callable'
    take_optional_bare(None)
    take_optional_bare(max)  # ERR incompatible type: 'function max' is not assignable to 'Callable'
    take_bare(Color)  # ERR incompatible type: 'type[Color]' is not assignable to 'Callable'
    take_bare(partial(fn, 1))  # ERR incompatible type: 'Callable[[], int]' is not assignable to 'Callable'
    x: Callable = fn  # ERR incompatible type: 'Callable[[int, str], int]' is not assignable to 'Callable'
    y: Callable = lambda q: q
    z: Callable = max  # ERR incompatible type: 'function max' is not assignable to 'Callable'
    zz: Callable = C  # ERR incompatible type: 'type[C]' is not assignable to 'Callable'
    zy: Callable = CallableObject()  # ERR incompatible type: 'CallableObject' is not assignable to 'Callable'
    zx: Callable = ident  # ERR incompatible type: 'function ident' is not assignable to 'Callable'
    w: list[Callable] = [fn, max, lambda: 1]  # ERR incompatible type: 'Callable[[int, str], int]' is not assignable to 'Callable'  # ERR incompatible type: 'Callable[[], int]' is not assignable to 'Callable'


class CallableObject:
    def __call__(self, a: int) -> int:
        return a


def __main__() -> int:
    return 0
