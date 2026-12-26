# Builtins and methods on operands that are absent, optional, generators or of another class: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import copy
import dataclasses
import functools
import cython
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Mapping
from copy import deepcopy
from dataclasses import asdict, dataclass
from enum import Enum, IntEnum, StrEnum
from math import sqrt
from cython.libcpp import vector
from cython.libc.stdint import uint8_t

from natpy import value_type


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


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Mode(StrEnum):
    A = "a"


@dataclass
class DC:
    a: int
    b: str = "x"


@value_type
@dataclass
class V:
    a: int


def fn(a: int, b: str = "x") -> int:
    return a


def gen(n: int) -> Iterator[int]:
    yield n


def gent(n: int) -> Iterator[tuple[int, str]]:
    yield (n, "a")


gt: type[C] = C


class K1:
    def __call__(self, a: int) -> int:
        return self(a)

    @classmethod
    def mk(cls) -> K1:
        return cls()


bb: bool = issubclass(gt, C)
bc: bool = issubclass(D, C)


def spreads_and_keywords(xs: list[int], tv: tuple[int, ...], tn: tuple[int, str] | None, it: int | None) -> None:
    print(*tv)
    print(*xs)
    print(*gen(1))
    print(1, flush=True)
    print(1, sep=None)
    print(gent(1), *gent(1))
    fn(*(1, "a"))
    sorted(Color, key=lambda q: q.value, reverse=True)
    next(gen(1), "a")
    next(gen(1), None)


def flags_and_identity(bn: bool | None, nv: vector[cython.int]) -> None:
    id = 3


class R1:
    def __reversed__(self) -> Iterator[int]:
        yield 1


class R2:
    def __reversed__(self) -> Iterable[int]:
        yield 1


class R3:
    def __reversed__(self) -> list[int]:
        return [1]


class R4:
    def __getitem__(self, i: int) -> int:
        return i


class R5(R4):
    def __len__(self) -> int:
        return 1


def numbers_and_methods(i: int, it: int | None, fl: float, fn2: float | None, u8: uint8_t, u64: cython.ulonglong, xs: list[int]) -> None:
    round(fl, i)
    max(u8, -1, 2.5)
    max(u8, -1)
    max(u8, i)
    max(u8, u8)
    max(u64, 1)
    max(u64, 1.5)
    max(1.5, 1)
    max("a", "b")
    i.bit_length()
    fl.is_integer()
    Level.LOW.bit_length()
    frozenset().union(xs)
    set().union(xs)
    set().union(*[xs])
    set().union()
    dict().get(1)
    {}.get("a")
    {}.pop("a")


def tuples_and_generators(tn: tuple[int, str] | None, t: tuple[int, str], cn: C | None) -> None:
    t[::0]
    t[::-1]
    t[0:1]


def mappings_and_modules(kv: Mapping[str, int], d: dict[str, int], dn: dict[str, int | None], od: OrderedDict[str, int], it: int | None) -> None:
    a: int = kv.get("a", default_value=1)
    b: int = kv.get("a", 1)
    b = d.pop("a", 1)
    c: int | None = d.get("a")
    c = dn.get("a", 1)
    c = dn.pop("a", 1)
    c = d.get("a", it)
    c = kv.get("a", it)
    c = kv.get("a", None)
    b = od.pop("a", 2)
    dict.fromkeys([1])
    dict.fromkeys([1], 2)
    OrderedDict.fromkeys(["a"], 2)
    copy.deepcopy([1])
    dataclasses.asdict(DC(1))


def spreads_and_keywords_rejected(xs: list[int], tv: tuple[int, ...], tn: tuple[int, str] | None, it: int | None) -> None:
    print(*missing)  # ERR name 'missing' is not defined  # ERR cannot unpack a value of type '<unknown>' with '*' in a display: it has no known element type (expected an iterable such as list[T], tuple[...], set[T], dict[K, V], str, range or an Iterable[T])
    print(*5)  # ERR cannot unpack a value of type 'int' with '*' in a display: it has no known element type (expected an iterable such as list[T], tuple[...], set[T], dict[K, V], str, range or an Iterable[T])
    print(*tn)  # ERR cannot unpack a possibly-None value of type 'tuple[int, str] | None' with '*': narrow it first (e.g. 'assert x is not None')
    print(1, flush=1)  # ERR print() flush= must be 'bool', not 'int'
    print(1, flush=it)  # ERR print() flush= must be 'bool', not 'int | None'
    print(1, sep=1)  # ERR print() sep= must be 'str' or None, not 'int'
    print(1, flush=missing)  # ERR name 'missing' is not defined
    print(1, **{"a": 1})  # ERR print() keyword '**' is not supported (only sep=, end= and flush=)
    print(1, file=1)  # ERR print() keyword 'file' is not supported (only sep=, end= and flush=)
    fn(*tn)  # ERR cannot spread '*' argument into 'fn': only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time -- a fixed tuple can be spread once it has a name
    fn(*gent(1))  # ERR cannot spread '*' argument into 'fn': only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time -- a fixed tuple can be spread once it has a name
    sorted(Color, foo=1)  # ERR sorted() takes an iterable, a 'key' and 'reverse'  # ERR '<' not supported between instances of 'Color' and 'Color': sorted()
    sorted(Color, fn, True)  # ERR cannot convert 'Callable[[int, str], int]' to 'Callable[[Color], int]': it takes 2 parameters, the slot passes 1 (wrap it in a lambda to pass fewer)
    sorted(Color, **{"key": 1})  # ERR sorted() takes an iterable, a 'key' and 'reverse'  # ERR '<' not supported between instances of 'Color' and 'Color': sorted()
    next(gen(1), missing)  # ERR name 'missing' is not defined
    next(gen(1), fn)  # ERR a function or lambda has no type of its own to be an 'object': give it to a 'Callable'-annotated variable first


def flags_and_identity_rejected(bn: bool | None, nv: vector[cython.int]) -> None:
    print(1, flush=bn)  # ERR print() flush= must be 'bool', not 'bool | None'
    id(nv)  # ERR id() needs an object with identity (a class instance, a list/dict/set/str, 'object'): 'cython.libcpp.vector[cython.int]' is a value that is copied, not shared; compare values with '==' or key by the value itself
    id = 3


def reversed_operands(a: R1, b: R2, c: R3, d: R4, e: R5, g: C, n: R5 | None) -> None:
    for q in reversed(a):
        x: int = q
    for q in reversed(b):
        x = q
    for q in reversed(c):
        x = q
    reversed(d)  # ERR reversed() argument must be a builtin iterable or a class defining '__reversed__' or '__getitem__' + '__len__', not 'R4'
    for q in reversed(e):
        x = q
    reversed(g)  # ERR reversed() argument must be a builtin iterable or a class defining '__reversed__' or '__getitem__' + '__len__', not 'C'
    reversed(n)  # ERR cannot reverse a possibly-None value of type 'R5 | None': narrow it first ('if x is not None:' or 'assert x is not None')
    reversed(missing)  # ERR name 'missing' is not defined


def numbers_and_methods_rejected(i: int, it: int | None, fl: float, fn2: float | None, u8: uint8_t, u64: cython.ulonglong, xs: list[int]) -> None:
    round(fl, it)  # ERR round() ndigits must be 'int', not 'int | None'
    pow(1, 2, 3, k=1)  # ERR 'pow()' with 3 positional arguments and keyword arguments is not supported by NatPy
    pow(1, 2, 2.0)  # ERR pow() with a modulus takes three int arguments
    pow(1, 2, None)  # ERR pow() with a modulus takes three int arguments
    pow(gen(1), 2)  # ERR pow() takes numbers, not 'Generator[int]'
    max(missing, 1)  # ERR name 'missing' is not defined  # ERR 'max()' arguments must all have the same type
    max(1, missing)  # ERR name 'missing' is not defined  # ERR 'max()' arguments must all have the same type
    max(u64, -1)  # ERR 'max()' cannot compare a 64-bit unsigned integer with a signed one: no type holds both; cython.cast one operand first
    max(u8, it)  # ERR 'max()' arguments must all have the same type
    max(C(1), D(1))  # ERR 'max()' arguments must all have the same type
    (5).from_bytes(b"a", "big")  # ERR 'int' object has no attribute 'from_bytes'
    i.from_bytes(b"a", "big")  # ERR 'int' object has no attribute 'from_bytes'
    i.nope()  # ERR 'int' object has no attribute 'nope'
    fn2.is_integer()  # ERR cannot call method 'is_integer' on a possibly-None value of type 'float | None': narrow it first ('if x is not None:' or 'assert x is not None')  # ERR 'float' object has no attribute 'is_integer'
    C(1).is_integer()  # ERR 'C' object has no attribute 'is_integer'
    missing.is_integer()  # ERR name 'missing' is not defined
    "a".is_integer()  # ERR 'str' object has no attribute 'is_integer'
    Mode.A.bit_length()  # ERR 'str' object has no attribute 'bit_length'
    set().union(1)  # ERR incompatible type: 'int' is not assignable to '_Iterable[object]'
    missing.__del__()  # ERR name 'missing' is not defined
    C(1).__del__()  # ERR 'C' object has no attribute '__del__'
    V(1).__del__()  # ERR '__del__' is not callable on a @value_type: it lowers directly into the struct's destructor and has no separate, user-invocable method form
    C(1).__init__()  # ERR '__init__' is not callable on an existing object: it runs once, as part of constructing one -- write 'super().__init__(...)' to reach a base class's
    missing.foo()  # ERR name 'missing' is not defined


def tuples_and_generators_rejected(tn: tuple[int, str] | None, t: tuple[int, str], cn: C | None) -> None:
    tn.count(1)  # ERR cannot call method 'count' on a possibly-None value of type 'tuple[int, str] | None': narrow it first ('if x is not None:' or 'assert x is not None')
    t.index(1, 2.0)  # ERR 'tuple.index' start/stop must be an 'int', not 'float'
    t.index(1, missing)  # ERR name 'missing' is not defined
    t.index(1, Level.LOW)  # ERR 'tuple.index' start/stop must be an 'int', not 'Level'
    t[5]  # ERR tuple index out of range: index 5 into a tuple of 2 element(s)
    t[-3]  # ERR tuple index out of range: index -3 into a tuple of 2 element(s)
    t[missing]  # ERR name 'missing' is not defined
    cn.m()  # ERR cannot call method 'm' on a possibly-None value of type 'C | None': narrow it first ('if x is not None:' or 'assert x is not None')


def mappings_and_modules_rejected(kv: Mapping[str, int], d: dict[str, int], dn: dict[str, int | None], od: OrderedDict[str, int], it: int | None) -> None:
    a: int = kv.get("a", default_value=1)
    c: int | None = d.get("a")
    c = dn.get("a", 1)
    c = dn.pop("a", 1)
    c = d.get("a", it)
    c = kv.get("a", it)
    c = kv.get("a", None)
    c = kv.get("a", missing)  # ERR name 'missing' is not defined
    c = kv.get("a", other=1)  # ERR unknown keyword argument 'other'; 'get' has no parameter of that name
    C.fromkeys([1])  # ERR type object 'C' has no attribute 'fromkeys'
    missing.fromkeys([1])  # ERR name 'missing' is not defined
    sqrt.fromkeys([1])  # ERR 'function' object has no attribute 'fromkeys'
    copy.copy(1)  # ERR NatPy's 'copy' has no 'copy', only 'deepcopy': use the container's own copy() or dataclasses.replace(x)
    copy.nope(1)  # ERR NatPy's 'copy' has no 'nope', only 'deepcopy'
    functools.nope(1)  # ERR module 'functools' has no attribute 'nope'


class K2:
    def go(self) -> int:
        return self(1)

    @classmethod
    def isc(cls, d: type[C]) -> bool:
        return issubclass(cls, d)  # ERR issubclass() cannot test a classmethod's 'cls': it names the class statically, with no run-time class object

    def isi(self, d: type[C]) -> bool:
        return issubclass(self, d)  # ERR issubclass()'s first argument must be a class or a 'type'-typed value, not 'K2'


def __main__() -> int:
    return 0
