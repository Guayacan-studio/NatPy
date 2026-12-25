# `functools.partial` of every kind of target, and the statistics of `lru_cache`: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import functools
import math
from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache, partial
from math import pi, sqrt
from typing import Callable, Protocol, overload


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


class D(C):
    pass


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


@dataclass
class DC:
    a: int
    b: str = "x"


def fn(a: int, b: str = "x") -> int:
    return a


def ident[T](a: T) -> T:
    return a


def gen(n: int) -> Iterator[int]:
    yield n


def kwo(a: int, *, k: list[float], j: int = 0) -> int:
    return a


gvar: int = 1
gt: type[C] = C


def dbl(a: int) -> int:
    return a * 2


gcb: Callable[[int], int] = dbl


def over() -> int:
    return 1


class Oi:
    @overload
    def __init__(self, a: int) -> None: ...
    @overload
    def __init__(self, a: str) -> None: ...
    def __init__(self, a: object) -> None:
        pass

    @overload
    def m(self, a: int) -> int: ...
    @overload
    def m(self, a: str) -> str: ...
    def m(self, a: object) -> object:
        return a


def variadic(*a: int) -> int:
    return 1


def keywords(**a: int) -> int:
    return 1


def targets[T](cbt: Callable[[T], int], cbv: Callable[[int], None], bare: Callable, cb2: Callable[[int, int], int], t: T, c: C) -> None:
    partial(cbv, 1)
    partial(cbv)
    partial(cb2, 1)
    partial(kwo, 1, k=[1])
    partial(kwo, 1, k=[1], j=2)
    partial(gcb, 1)
    partial(C.make)
    partial(DC, 1)
    partial(DC, 1, b="q")
    partial(D)
    partial(c.m, 1)
    partial(Box(1).get)


gp: Callable[[], int] = partial(fn, 1)
gp2: Callable[[], int] = partial(fn, gvar)


class LC2:
    @lru_cache
    def im(self, a: int) -> int:
        return a

    def nm(self) -> int:
        return 1


class LD(LC2):
    lc: LC2
    xs: list[LC2]


@lru_cache
def cf(a: int) -> int:
    return a


def cache_paths(c: LC2, d: LD, n: LC2 | None, i: int) -> None:
    c.im.cache_info()
    LC2.im.cache_clear()
    d.im.cache_info()
    d.lc.im.cache_info()
    (c).im.cache_info()
    cf.cache_clear()


def targets_rejected[T](cbt: Callable[[T], int], cbv: Callable[[int], None], bare: Callable, cb2: Callable[[int, int], int], t: T, c: C) -> None:
    partial(cbt)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(cbt, t)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(bare, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(pi, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(Oi, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(Oi(1).m, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)  # ERR 'm' is declared with @overload and cannot be used as a value (functions-and-calls.md §11) -- call it, annotate the target with the exact 'Callable[[...], R]' shape of one overload, or wrap the call in a lambda
    partial(C(1).make)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(C(1).s, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(gen, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(gen)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(variadic, 1)  # ERR partial() cannot bind a function with '*args' or '**kwargs' parameters; wrap it in a lambda (functions-and-calls.md §12)
    partial(keywords, a=1)  # ERR partial() cannot bind a function with '*args' or '**kwargs' parameters; wrap it in a lambda (functions-and-calls.md §12)
    partial(kwo, 1)  # ERR keyword-only parameter 'k' must be bound by keyword in partial() (functions-and-calls.md §12)
    partial(kwo, 1, zz=1)  # ERR partial() got an unexpected keyword argument 'zz'
    partial(fn, 1, a=2)  # ERR partial() got multiple values for argument 'a'
    partial(math.sqrt, 1.0)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(math.nope, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)  # ERR module 'math' has no attribute 'nope'
    partial(math.pi, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(functools.reduce, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(str, "a", "b")  # ERR partial() binds 2 positional argument(s) but the callable takes 0
    partial(Color, 1)  # ERR partial() binds 1 positional argument(s) but the callable takes 0
    partial(C, "a")  # ERR incompatible type: 'str' is not assignable to 'int'
    partial(fn, missing)  # ERR name 'missing' is not defined
    partial(fn, "a")  # ERR incompatible type: 'str' is not assignable to 'int'
    partial(Protocol, 1)  # ERR partial() binds 1 positional argument(s) but the callable takes 0
    partial(print, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)  # ERR 'print' is a compiler builtin with no declaration to take a reference to: it can only be passed where the expected argument type is known (a 'Callable[[T], U]' parameter or annotation) -- here, annotate the target or wrap it in a lambda, e.g. 'lambda x: print(x)'
    partial(object)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(missing.foo, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)  # ERR name 'missing' is not defined
    partial(fn, -t)  # ERR incompatible type: 'T' is not assignable to 'int'
    partial(lambda q: q, 1)  # ERR partial() of a lambda: write the bound value inside the lambda instead (functions-and-calls.md §12)
    partial()  # ERR partial() needs a function, class or callable as its first argument
    partial(*[1])  # ERR partial() cannot bind a '*' spread: the number of bound arguments must be known at compile time (functions-and-calls.md §12)  # ERR cannot spread '*' argument into this call: only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time -- a fixed tuple can be spread once it has a name
    partial(fn, **{"a": 1})  # ERR partial() cannot bind a '**' spread: the bound keywords must be named at compile time (functions-and-calls.md §12)
    partial(Box, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(ident, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(3, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)


def nested_defs() -> None:

    def kk(a: int, *, k: int = 1) -> int:
        return a

    def k2(a: int, *, k: int) -> int:
        return a

    def k3(a: int, b: int) -> int:
        return a
    k3 = lambda a, b: 1
    partial(kk, 1)  # ERR nested def 'kk' has the keyword-only parameter 'k', so it has no positional Callable signature to pass as a value -- wrap it in a lambda
    partial(kk, 1, k=2)
    partial(k2, 1, k=2)
    partial(k2, 1)  # ERR nested def 'k2' has the keyword-only parameter 'k', so it has no positional Callable signature to pass as a value -- wrap it in a lambda
    partial(k3, 1)
    partial(k3, b=1)  # ERR partial() got an unexpected keyword argument 'b'
    lam = lambda q: q
    partial(lam, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial = 3


def cache_paths_rejected(c: LC2, d: LD, n: LC2 | None, i: int) -> None:
    LC2.im.cache_clear(1)  # ERR 'cache_clear' takes no arguments
    LC2.im.cache_clear(k=1)  # ERR 'cache_clear' takes no arguments
    LC2.nope.cache_clear()  # ERR type object 'LC2' has no attribute 'nope'
    LC2.nm.cache_clear()  # ERR 'LC2.nm' is an instance method and has no bound receiver here -- read it from an instance ('obj.nm') or wrap the call in a lambda
    d.xs[0].cache_info()  # ERR 'LC2' object has no attribute 'cache_info'
    c.cache_info()  # ERR 'LC2' object has no attribute 'cache_info'
    i.cache_info()  # ERR 'int' object has no attribute 'cache_info'
    i.foo.cache_info()  # ERR 'int' object has no attribute 'foo'
    missing.cache_info()  # ERR name 'missing' is not defined
    missing.im.cache_info()  # ERR name 'missing' is not defined
    math.sqrt.cache_info()  # ERR 'function' object has no attribute 'cache_info'
    math.nope.cache_info()  # ERR module 'math' has no attribute 'nope'
    sqrt.cache_info()  # ERR 'function' object has no attribute 'cache_info'
    gvar.cache_info()  # ERR 'int' object has no attribute 'cache_info'
    gt.im.cache_info()  # ERR type object 'C' has no attribute 'im'
    LC2(1).im.cache_info()  # ERR 'LC2()' takes no arguments: neither 'LC2' nor any base class declares '__init__' (and it is not a @dataclass), so it is constructed as 'LC2()'
    fn.cache_info()  # ERR 'function' object has no attribute 'cache_info'
    "a".cache_info()  # ERR 'str' object has no attribute 'cache_info'


def shadowed_cached_function(cf: int) -> None:
    cf.cache_info()  # ERR 'int' object has no attribute 'cache_info'


def __main__() -> int:
    return 0
