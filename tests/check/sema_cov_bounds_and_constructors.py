# Bounds of type parameters, copies, final classes and constructors: each line's exact diagnostics (testing.md §4)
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


class T0(Protocol):
    def m(self, a: int = 1) -> int: ...


class T1(T0, Protocol):
    v: int


class T2(Protocol):
    @property
    def q(self) -> int: ...


class T3(Protocol):
    @property
    def q(self) -> int: ...
    @q.setter
    def q(self, v: int) -> None: ...


class T4(Protocol):
    def __lt__(self, o: T4) -> bool: ...


class T5(Protocol):
    pass


class T6(Protocol):
    def __str__(self) -> str: ...


class T7(Protocol):
    def __len__(self) -> int: ...


class T8(Protocol):
    def __eq__(self, o: object) -> bool: ...
    v: int


class T9(Protocol):
    def __init__(self) -> None: ...
    def upper(self) -> str: ...


class U1:
    q: int = 1


class U2:
    v: int = 1


class U4[X: T5]:
    pass


def t1[X: T1](a: X) -> int:
    return a.m()


def t2[X: T2](a: X) -> int:
    return a.q


def t3[X: T3](a: X) -> int:
    return a.q


def t4[X: T4](a: X) -> bool:
    return a < a


def t5[X: T5](a: X) -> None:
    pass


def t6[X: T6](a: X) -> str:
    return str(a)


def t7[X: T7](a: X) -> int:
    return len(a)


def t8[X: T8](a: X) -> None:
    pass


def t9[X: T9](a: X) -> str:
    return a.upper()


def tc[X: C](a: X) -> int:
    return a.x


def tf[X: StrEnum](a: X) -> str:
    return a.upper()


def tg[X: (int, str)](a: X) -> X:
    return a


def tj[X: C = C](a: list[X]) -> int:
    return 1


def tl(a: Enum) -> str:
    return a.name


def tm(a: IntEnum) -> int:
    return a


def tn(a: StrEnum) -> str:
    return a


class P1:
    x: int = 1


@dataclass
class P2:
    a: P1


@dataclass
class P3:
    a: list[int]
    n: list[P3]


@dataclass
class P4:
    a: list[P1]


@value_type
@dataclass
class P5:
    a: int
    t: tuple[int, str]


class Q0:
    def base(self, a: int) -> int:
        return a


@final
class Q1(Q0):
    def base(self, a: int) -> int:
        return a

    def t[T](self, a: T) -> int:
        return 1

    @staticmethod
    def s(a: C) -> int:
        return 1


@final
class Q2[T]:
    def own(self, a: C) -> int:
        return 1


@final
class Q3(Err):
    def own(self, a: C) -> int:
        return 1


@final
class Q4(ValueError):
    def own(self, a: C) -> int:
        return 1


class G0:
    def it(self) -> Iterator[int]:
        return iter([1])

    @classmethod
    def cg(cls) -> Iterator[int]:
        yield 1


class G1(G0):
    def it(self) -> Iterator[int]:
        yield 1


class G2(G1):
    def it(self) -> Iterator[int]:
        yield 3


class G3(ValueError):
    def it(self) -> Iterator[int]:
        yield 3


@dataclass(init=False)
class H0:
    a: int


@value_type
@dataclass
class W0:
    a: int


@value_type
@dataclass
class W1(W0):
    b: int


@value_type
@dataclass
class W2[T]:
    a: T


def t4_c_1_1() -> None:
    y = t4((C(1), 1))  # ERR type argument 'tuple' does not satisfy the bound 'T4' of type parameter 'X' of 't4': it has no '__lt__'


def f_lt_f[E1: Enum](f: E1) -> None:
    y = f < f  # ERR '__lt__' is not available on type parameter 'E1' (its bound 'Enum' is not a class this module can see) -- give it a bound, e.g. '[E1: SomeBase]'


def tl_mode_a() -> None:
    y = tl(Mode.A)  # ERR argument of type 'Mode' (an StrEnum) cannot bind parameter 'a' of 'tl', declared 'Enum'


def t8_a[A](a: A) -> None:
    y = t8(a)  # ERR type parameter 'A' does not satisfy the bound 'T8' of type parameter 'X' of 't8' -- give it that bound, '[A: T8]'


def t2_mode_a() -> None:
    y = t2(Mode.A)  # ERR type argument 'Mode' does not satisfy the bound 'T2' of type parameter 'X' of 't2': it has no 'q'


def tg_c_c_1() -> None:
    y = tg[C](C(1))  # ERR type argument 'C' is not a member of the constraint set of type parameter 'X' of 'tg' -- must be one of (int, str)


def tc_f[E1: Enum](f: E1) -> None:
    y = tc(f)


def t4_1() -> None:
    y = t4([1])


def t4_mode_a() -> None:
    y = t4(Mode.A)


def t9_d[C1: (int, str)](d: C1) -> None:
    y = t9(d)  # ERR type parameter 'C1' does not satisfy the bound 'T9' of type parameter 'X' of 't9' -- give it that bound, '[C1: T9]'


def t1_c() -> None:
    y = t1(C)  # ERR type argument 'type' does not satisfy the bound 'T1' of type parameter 'X' of 't1': it has no 'v'


def t4_call() -> None:
    y = t4(())


def t3_u1_call() -> None:
    y = t3(U1())


def t1_box_1() -> None:
    y = t1(Box(1))  # ERR type argument 'Box' does not satisfy the bound 'T1' of type parameter 'X' of 't1': it has no 'm'


def tj_box_1() -> None:
    y = tj(Box(1))  # ERR incompatible type: 'Box[int]' is not assignable to 'list[X]'


def t2_level_low() -> None:
    y = t2(Level.LOW)  # ERR type argument 'Level' does not satisfy the bound 'T2' of type parameter 'X' of 't2': it has no 'q'


def t6_c_1_1() -> None:
    y = t6((C(1), 1))


def tf_color_red() -> None:
    y = tf(Color.RED)  # ERR argument of type 'Color' (an Enum) cannot bind parameter 'a' of 'tf', declared 'StrEnum'


def tf_level_low() -> None:
    y = tf(Level.LOW)  # ERR argument of type 'Level' (an IntEnum) cannot bind parameter 'a' of 'tf', declared 'StrEnum'


def tn_valueerror_a() -> None:
    y = tn(ValueError("a"))  # ERR incompatible type: 'ValueError' is not assignable to 'StrEnum'


def t2_g[F1: IntEnum](g: F1) -> None:
    y = t2(g)  # ERR type parameter 'F1' does not satisfy the bound 'T2' of type parameter 'X' of 't2' -- give it that bound, '[F1: T2]'


def t4_a[A](a: A) -> None:
    y = t4(a)  # ERR type parameter 'A' does not satisfy the bound 'T4' of type parameter 'X' of 't4' -- give it that bound, '[A: T4]'


def t5_a[A](a: A) -> None:
    y = t5(a)


def tl_h[G1: StrEnum](h: G1) -> None:
    y = tl(h)


def tm_d[C1: (int, str)](d: C1) -> None:
    y = tm(d)


def u4_a[A](a: A) -> None:
    y = U4(a)  # ERR 'U4()' takes no arguments: neither 'U4' nor any base class declares '__init__' (and it is not a @dataclass), so it is constructed as 'U4()'  # ERR cannot infer the type arguments of 'U4()' -- write them, e.g. 'U4[object]()', or annotate the variable


def d_v[C1: (int, str)](d: C1) -> None:
    y = d.v  # ERR 'v' is not available on every type in the constraint set of 'C1' (int, str)


def g_lt_g[F1: IntEnum](g: F1) -> None:
    y = g < g


def h_lt_h[G1: StrEnum](h: G1) -> None:
    y = h < h


def sorted_d[C1: (int, str)](d: C1) -> None:
    y = sorted([d])


def copy_deepcopy_m_copy_deepcopy_r_copy_deepcopy_s[T](m: P4, r: list[int | None], s: list[T]) -> None:
    copy.deepcopy(m)  # ERR deepcopy() does not support type 'sema_cov_bounds_and_constructors.P1' -- only primitives, str, list/dict/set/frozenset/tuple of supported types, and @dataclass instances with supported fields are deep-copyable
    copy.deepcopy(r)  # ERR deepcopy() does not support type 'Optional[int]' -- only primitives, str, list/dict/set/frozenset/tuple of supported types, and @dataclass instances with supported fields are deep-copyable
    copy.deepcopy(s)  # ERR deepcopy() does not support type 'T' -- only primitives, str, list/dict/set/frozenset/tuple of supported types, and @dataclass instances with supported fields are deep-copyable
    copy.deepcopy(None)
    copy.deepcopy(True)
    copy.deepcopy(())  # ERR deepcopy() does not support type 'tuple' -- only primitives, str, list/dict/set/frozenset/tuple of supported types, and @dataclass instances with supported fields are deep-copyable


def a_t_1_a_s_c_1_e_own_c_1(a: Q1, e: Q4) -> None:
    a.t(1)
    a.s(C(1))
    e.own(C(1))


def for_i_in_b_cg_call_print_i_for_i_in_e_it_call(b: G1, e: G3) -> None:
    for i in b.cg():
        print(i)
    for i in e.it():
        print(i)


def h0_1() -> None:
    H0(1)  # ERR 'H0()' takes no arguments: neither 'H0' nor any base class declares '__init__' (and it is not a @dataclass), so it is constructed as 'H0()'


def cython_offsetof_int_x(x: W2[int]) -> None:
    cython.offsetof(int, "x")  # ERR offsetof() requires a @value_type, not 'int'


def __main__() -> int:
    return 0
