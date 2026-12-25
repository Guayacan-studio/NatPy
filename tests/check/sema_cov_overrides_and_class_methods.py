# Override defaults and results, class variables and methods called through classes, instances and `type` values: each line's exact diagnostics (testing.md §4)
from __future__ import annotations

import math
import cython
from abc import ABC, abstractmethod
from array import array
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from cython.libc.stdint import uint8_t
from cython.libcpp import vector
from enum import Enum, IntEnum, StrEnum
from typing import Callable, ClassVar, Final, Protocol, cast

from natpy import value_type
from natpy import __emit_cpp__
import copy
import functools
from functools import partial, wraps, lru_cache
from typing import final, Any, Generic, NoReturn, overload, runtime_checkable
from cython.libcpp import unordered_map, unordered_set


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


class Rich:
    def __add__(self, o: Rich) -> Rich:
        return self

    def __eq__(self, o: object) -> bool:
        return True

    def __hash__(self) -> int:
        return 1

    def __lt__(self, o: Rich) -> bool:
        return True

    def __len__(self) -> int:
        return 1

    def __getitem__(self, i: int) -> int:
        return i

    def __setitem__(self, i: int, v: int) -> None:
        pass

    def __contains__(self, i: int) -> bool:
        return True

    def __call__(self, i: int) -> int:
        return i

    def __neg__(self) -> Rich:
        return self

    def __bool__(self) -> bool:
        return True

    def __iter__(self) -> Iterator[int]:
        return iter([1])

    def __enter__(self) -> Rich:
        return self

    def __exit__(self, a: object, b: object, c: object) -> None:
        pass


@value_type
@dataclass
class V:
    a: int
    b: float = 0.0


@dataclass
class DC:
    a: int
    b: str = "x"


class Color(Enum):
    RED = 1
    GREEN = 2


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Mode(StrEnum):
    A = "a"
    B = "b"


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v


class Shape(ABC):
    @abstractmethod
    def area(self) -> float: ...


class HasM(Protocol):
    def m(self, a: int = 1) -> int: ...


class Err(Exception):
    pass


LIMIT: Final[int] = 3
table: dict[str, int] = {"a": 1}


def fn(a: int, b: str = "x") -> int:
    return a


def none_fn(a: int) -> None:
    pass


def ident[T](a: T) -> T:
    return a


def gen(n: int) -> Iterator[int]:
    yield n


def many(*args: int, **kwargs: int) -> int:
    return len(args)


class O0:
    def a(self, x: int = 1) -> int:
        return x

    def e(self, x: int = 1 + 2) -> int:
        return x

    def f(self, x: tuple[int, int] = (1, 2)) -> int:
        return 1

class O2(O0):
    def a(self, x: int = True) -> int:  # ERR override 'O2.a' changes the default of 'x' from the one 'O0.a' declares: a call through a 'O0' reference would use the base method's default, where CPython uses the overriding method's -- give the override the same literal default, or default it to None and compute the value in the body
        return x

    def e(self, x: int = 1 + 2) -> int:
        return x

    def f(self, x: tuple[int, int] = (1, 2)) -> int:  # ERR override 'O2.f' re-evaluates the default of 'x' that 'O0.f' declares, giving each method its own 'tuple[int, int]' object: a call through a 'O0' reference would use the base method's default, where CPython uses the overriding method's -- give the override the same literal default, or default it to None and compute the value in the body
        return 1

class O3(O0):
    def d(self, x: bool = True, y: float = 1, z: str = "a", w: bytes = b"a") -> int:
        return 1

class O4(O0):
    def m(self, x: object = -1) -> int:
        return 1

class N0:
    def a(self) -> int:
        return 1

    def d(self, *, k: int) -> int | None:
        return 1

    def __len__(self) -> int:
        return 1

    @overload
    def k(self, x: int) -> int: ...
    @overload
    def k(self, x: str) -> int: ...
    def k(self, x: object) -> int:
        return 1

    def l(self, x: int) -> int:
        return 1

    def m(self) -> str | None:
        return None

class N1(N0):
    def a(self) -> None:  # ERR override 'N1.a' returns None where 'N0.a' returns 'int'
        pass

    def d(self, *, k: int) -> None:  # ERR override 'N1.d' is declared '-> None' over 'N0.d', a generic or keyword-only method returning 'int | None': declare the override's return type as the base does and return None from it
        pass

    def __len__(self) -> None:
        pass

    def k(self, x: int) -> None:  # ERR 'N1.k' overrides 'N0.k', and an overloaded method may only override one whose overload set is identical, signature for signature (functions-and-calls.md §11)
        pass

    @overload
    def l(self, x: int) -> None: ...
    @overload
    def l(self, x: str) -> None: ...
    def l(self, x: object) -> None:  # ERR 'N1.l' overrides 'N0.l', and an overloaded method may only override one whose overload set is identical, signature for signature (functions-and-calls.md §11)
        pass

class N2[T](N0):
    def m(self) -> None:  # ERR override 'N2.m' is declared '-> None' over 'N0.m', a generic or keyword-only method returning 'str | None': declare the override's return type as the base does and return None from it
        pass

class F0:
    a: int
    b: int | None
    c: list[int]
    k: ClassVar[int] = 1

class I0:
    v: int = 1

class I1(I0):
    def __iadd__(self, o: int) -> I1:
        return self

class I2:
    def __add__(self, o: int) -> I2:
        return self

class I3(I2):
    def __iadd__(self, o: int) -> I2:
        return self

class R0:
    def __add__(self, o: R0) -> int:
        return 1

    def __sub__(self, o: R0) -> None:
        pass

    def __mul__(self, o: R0) -> int:
        return 1

    def __truediv__(self, o: R0) -> None:
        pass

class R1(R0):
    def __radd__(self, o: R0) -> str:  # ERR 'R1.__radd__' returns 'str' where 'R0.__add__' returns 'int': Python asks it first when the left operand is a 'R0'
        return "a"

    def __rsub__(self, o: R0) -> None:
        pass

    def __rmul__(self, o: R0) -> None:  # ERR 'R1.__rmul__' returns 'None' where 'R0.__mul__' returns 'int': Python asks it first when the left operand is a 'R0'
        pass

    def __rtruediv__(self, o: R0) -> int:  # ERR 'R1.__rtruediv__' returns 'int' where 'R0.__truediv__' returns 'None': Python asks it first when the left operand is a 'R0'
        return 1

class K1:
    @classmethod
    def who(cls) -> type[K1]:
        return cls  # ERR incompatible type: 'K1' is not assignable to 'type[K1]'

class K2(K1):
    pass

@final
class K3(K1):
    pass

@final
class K4:
    @classmethod
    def who(cls) -> type[K4]:
        return cls  # ERR incompatible type: 'K4' is not assignable to 'type[K4]'

@value_type
@dataclass
class K5:
    a: int

class K6[T]:
    @classmethod
    def who(cls) -> str:
        return cls.__name__  # ERR '__name__' is not supported on this expression -- only a class/type value (a bare class name, type(x), x.__class__) or a directly-named function has '__name__'; an instance does not (matching CPython's AttributeError there)

    @staticmethod
    def dep(a: list[T]) -> int:
        return 1

    @staticmethod
    def none(a: int) -> None:
        pass

class K7(K6[int]):
    pass

class K8[B: C, X: (int, str)]:
    @staticmethod
    def st() -> int:
        return 1

class S1:
    @staticmethod
    def st(a: int) -> int:
        return a


def e_who_call_t_who_call_k6_dep_1(e: K4, t: type[K1]) -> None:
    e.who()
    t.who()  # ERR classmethod 'K1.who' uses 'cls' as a class value, and NatPy binds 'cls' statically to 'K1'; this call may run it for a subclass (through an instance, 'cls' or a 'type' value), where CPython would bind 'cls' to that class -- call it as 'K1.who(...)', or override it in the subclass
    K6.dep([1])  # ERR 'K6.dep' depends on the type parameters of 'K6': name them in the call ('K6[...].dep(...)')
    K6.none(1)
    K8.st()


def __main__() -> int:
    return 0
