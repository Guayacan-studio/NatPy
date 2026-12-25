# Tests that prove nothing, on operands and classes of every kind: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable, ClassVar

from natpy import __emit_cpp__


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


class D(C):
    def m(self, a: int = 1) -> int:
        return a


class Sink[T](ABC):
    @abstractmethod
    def put(self, v: T) -> int: ...


def walruses_of_nothing() -> None:
    if (a := None):
        pass
    if (b := missing):  # ERR name 'missing' is not defined
        pass
    while (c := missing) is not None:  # ERR name 'missing' is not defined
        pass


def wrong_calls_in_tests(x: C | None, z: object) -> None:
    if type() is C:  # ERR 'type()' with 0 positional arguments is not supported by NatPy
        pass
    if type(x) is missing:  # ERR name 'missing' is not defined
        pass
    if isinstance(z):  # ERR 'isinstance()' with 1 positional argument is not supported by NatPy
        pass
    if isinstance():  # ERR 'isinstance()' with 0 positional arguments is not supported by NatPy
        pass
    if isinstance(z, ()):
        z.m()  # ERR 'object' object has no attribute 'm'
    if isinstance(z, 3):  # ERR isinstance()'s second argument must be a class name or a 'type'-typed value
        pass
    if isinstance(z, list[missing]):  # ERR unresolved type name 'missing'
        pass
    if isinstance(z, missing[int]):  # ERR unresolved type name 'missing'
        pass
    if isinstance(x, missing[int]):  # ERR unresolved type name 'missing'  # ERR unresolved type name 'missing'
        pass
    if isinstance(missing, C):  # ERR name 'missing' is not defined
        pass


def licensed_by_variance(s: Sink[C], t: Sink[C] | None) -> int:
    assert isinstance(s, Sink[D])
    if t is not None and isinstance(t, Sink[D]):
        t.put(D(2))
    return s.put(D(3))


def class_values(z: object, n: int, t: type[C], u: type[C] | None, w: type) -> None:
    if isinstance(z, t):
        z.m()
    if isinstance(z, u):
        z.m()  # ERR 'object' object has no attribute 'm'
    if isinstance(z, w):
        z.m()  # ERR 'object' object has no attribute 'm'
    if isinstance(n, t):
        n.m()  # ERR 'int' object has no attribute 'm'


def comparisons_with_none(x: C | None) -> None:
    if None is None:
        pass
    q = None
    if q is None:
        pass
    if None is not x:
        x.m()
    if None is x:
        x.m()  # ERR cannot call method 'm' on a possibly-None value of type 'C | None': narrow it first ('if x is not None:' or 'assert x is not


def shadowed_builtins(isinstance: Callable[[object, object], bool], type: Callable[[object], object], z: C | None) -> None:
    if isinstance(z, C):
        z.m()  # ERR cannot call method 'm' on a possibly-None value of type 'C | None': narrow it first ('if x is not None:' or 'assert x is not
    if type(z) is C:
        z.m()  # ERR cannot call method 'm' on a possibly-None value of type 'C | None': narrow it first ('if x is not None:' or 'assert x is not


def rebound_in_a_loop(c: C | None, d: C | None, e: C | None, f: C | None, n: int, m: dict[str, C | None]) -> None:
    assert c is not None and d is not None and e is not None and f is not None
    while n > 0:
        c.m()  # ERR cannot call method 'm' on a possibly-None value of type 'C | None': narrow it first ('if x is not None:' or 'assert x is not
        d.m()  # ERR cannot call method 'm' on a possibly-None value of type 'C | None': narrow it first ('if x is not None:' or 'assert x is not
        e.m()  # ERR cannot call method 'm' on a possibly-None value of type 'C | None': narrow it first ('if x is not None:' or 'assert x is not
        f.m()  # ERR cannot call method 'm' on a possibly-None value of type 'C | None': narrow it first ('if x is not None:' or 'assert x is not
        n -= 1
        c = C(n)
        d, k = None, 1
        (e := None)
        [f, k] = m["a"], 1


def leaves_through_emitted_code(c: C | None, d: C | None, e: C | None, f: C | None, g: C | None) -> int:
    if c is None:
        __emit_cpp__(" return 1;")
    if d is None:
        __emit_cpp__("throw 1;")
    if e is None:
        __emit_cpp__("(void)e;")
    if f is None:
        __emit_cpp__("  ")
    if g is None:
        __emit_cpp__()  # ERR __emit_cpp__() requires exactly one string-literal argument
    c.m()
    d.m()
    e.m()  # ERR cannot call method 'm' on a possibly-None value of type 'C | None': narrow it first ('if x is not None:' or 'assert x is not
    f.m()  # ERR cannot call method 'm' on a possibly-None value of type 'C | None': narrow it first ('if x is not None:' or 'assert x is not
    g.m()  # ERR cannot call method 'm' on a possibly-None value of type 'C | None': narrow it first ('if x is not None:' or 'assert x is not
    return 1


def leaves_through_a_break_of_finally(c: C | None) -> None:
    while c is not None:
        try:
            pass
        finally:
            break  # ERR 'break' inside 'finally' is not allowed (it would discard an in-flight exception; PEP 765)
    c.m()  # ERR cannot call method 'm' on a possibly-None value of type 'C | None': narrow it first ('if x is not None:' or 'assert x is not


def __main__() -> int:
    return 0
