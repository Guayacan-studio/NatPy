# natpy-test: kind=native-only expect=run
# summary: macros captured from a header as float, int and bool; signed native literals; divmod, round, pow, abs, max
#   and min on native numbers; C++ that reads fields, properties, module variables, generators and parameters
#   whose names are swapped, or that has using lines of its own; the class of a native value; a generator cast to an
#   iterator of its items
# exercises: 01-type-system/primitives.md, 04-compiler-internals/cpp-glue.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from typing import cast
import cython
from cython.libcpp import vector
from natpy import __cpp_include__, __emit_cpp__, value_type
__cpp_include__('<cfloat>', undef_capture={'DBL_MAX': float, 'DBL_DIG': int})
__cpp_include__('<climits>', undef_capture={'INT_MAX': int, 'CHAR_BIT': bool})
__cpp_include__('<cfloat>', undef_capture={'DBL_DIG': int})
__cpp_include__('errno.h')


def caps() -> bool:
    __emit_cpp__('return natpy_captured_DBL_MAX() > 1.0 && natpy_captured_DBL_DIG() == 15 && natpy_captured_CHAR_BIT();')
    return True


def lits() -> float:
    a: cython.float = -5
    b: cython.double = +5
    c: cython.int = -7
    d: cython.int = +7
    e: cython.longlong = -9223372036854775808
    f: cython.double = -9223372036854775808
    g: cython.float = -1.5
    return a + b + c + d + g + (1.0 if e < 0 else 0.0) + (1.0 if f < 0.0 else 0.0)


def ops(a: cython.int, b: cython.int, x: cython.double, y: cython.double, z: cython.float) -> list[float]:
    p = divmod(x, y)
    q = divmod(a, b)
    r = divmod(z, z)
    return [p[0], p[1], float(q[0]), float(q[1]), float(r[0]), float(round(x)), round(x, 1), float(round(a)), float(round(a, 1)), float(round(z)), pow(x, y), float(pow(a, b)), float(pow(z, z)), abs(x), float(max(a, 3)), float(min(x, 2))]


def vec() -> int:
    v: vector[cython.int] = vector[cython.int]()
    v.push_back(3)
    v.push_back(4)
    n: cython.int = 2
    t = 0
    for i in range(n):
        t += v[i]
    return t + sum([v[i] for i in range(2)])


def glue(n: cython.int, b: bytes, a: int) -> int:
    __emit_cpp__('return n + a + b[0];', n=n, a=a, b=b)
    return 0
BS: bytes = b"xyz"


class Own:
    data: bytes
    n: int

    def __init__(self) -> None:
        self.data = b"abc"
        self.n = 1

    @property
    def prop(self) -> bytes:
        return self.data

    def read(self) -> int:
        __emit_cpp__('return d[0] + p[1] + g[2];', d=self.data, p=self.prop, g=BS)
        return 0


def wide(a: int) -> int:
    __emit_cpp__("""
using namespace std;
using Wide =
    long;
int64_t a_x = a; return static_cast<int64_t>(static_cast<Wide>(a_x));""", a=a)
    return 0


def other_names(n: cython.int) -> int:
    g = gen(4)
    __emit_cpp__('int64_t t_ = m; for (auto x : it) t_ += x; return t_;', it=g, m=n)
    return 0


class Cell:
    data: bytearray

    def __init__(self) -> None:
        self.data = bytearray(b"abc")

    def first(self) -> int:
        return __emit_cpp__[int]('static_cast<int64_t>(d[0])', stores=False, d=self.data)


def swap(a: int, b: int) -> int:
    __emit_cpp__('return a * 10 + b;', a=b, b=a)
    return 0


def unused(a: int, b: int) -> int:
    __emit_cpp__('return a;', a=b, b=a)
    return 0


def one(a: str) -> int:
    __emit_cpp__('return a->len();', a=a)
    return 0


def gen(n: int) -> Iterator[int]:
    yield n


def genglue() -> int:
    g = gen(4)
    __emit_cpp__('int64_t t_ = 0; for (auto x : g) t_ += x; return t_;', g=g)
    return 0


def exprs(a: int) -> int:
    x: int = __emit_cpp__[int]('a + 1', a=a)
    return x


def kinds() -> list[str]:
    n: cython.int = 5
    d: cython.double = 1.5
    v: vector[cython.int] = vector[cython.int]()
    return [type(n).__name__, type(d).__name__, str(type(v) is type(v))]


def cast_iterator() -> list[int]:
    out: list[int] = []
    for x in cast(Iterator[int], gen(3)):
        out.append(x)
    return out


@value_type
class Pair:
    xs: list[int]
    n: int

    def __init__(self, n: int) -> None:
        self.xs = [n]
        self.n = n


def total(p: Pair, more: list[Pair]) -> int:
    more.append(p)
    return p.n + len(p.xs)


def of_container() -> int:
    v: vector[Pair] = vector[Pair]()
    v.push_back(Pair(4))
    return total(v.front(), [])


def parameterized(o: object, cb: Callable[[int], int]) -> list[bool]:
    g = gen(1)
    out = [isinstance(g, Iterator[int]), isinstance(g, Iterable[int]), isinstance(g, Iterator[str])]
    return out + [isinstance(o, tuple[int, ...]), isinstance(o, tuple[int, int]), isinstance(cb, tuple[int, ...])]


def underscored(a: int, a_b: int) -> int:
    return __emit_cpp__[int]('a_b * 2', a=a, a_b=a_b)


def one_of(o: object) -> list[bool]:
    g = gen(1)
    assert isinstance(gen(1), Iterator[int]) and isinstance(gen(1), Iterable[int]) and not isinstance(gen(1), Iterator[str])
    return [isinstance(g, (Pair, Iterator[int])), isinstance(g, (Pair, Iterator[str])), isinstance(o, (Pair, tuple[int, ...]))]


def of_shape[T](t: T) -> list[bool]:
    return [isinstance(t, tuple[int, int]), isinstance(t, tuple[int, ...])]


def lengths(xs: list[int], xs_n: int) -> int:
    return __emit_cpp__[int]('xs_n * 2', xs=xs, xs_n=xs_n)


def test_native() -> None:
    assert one_of((1, 2)) == [True, False, True] and one_of("a") == [True, False, False]
    assert lengths([1], 3) == 6
    assert of_shape((1, 2)) == [True, False] and of_shape(3) == [False, False]
    e: Exception = ValueError(1)
    assert not isinstance(e, tuple[int, int]) and not isinstance(e, tuple[int, ...])
    assert of_container() == 5
    assert parameterized((1, 2), exprs) == [True, True, False, True, True, False]
    assert parameterized("a", exprs) == [True, True, False, False, False, False]
    assert underscored(1, 3) == 6
    assert str(kinds()) == "['int', 'float', 'True']"
    assert cast_iterator() == list(gen(3))
    assert str(caps()) == 'True'
    assert str(lits()) == '0.5'
    assert str(ops(7, 2, 7.5, 2.0, 1.5)) == '[3.0, 1.5, 3.0, 1.0, 1.0, 8.0, 7.5, 7.0, 7.0, 2.0, 56.25, 49.0, 1.837117314338684, 7.5, 7.0, 2.0]'
    assert str(vec()) == '14'
    assert str(glue(1, b"a", 2)) == '100'
    assert str(Own().read()) == '317'
    assert str(swap(1, 2)) == '21'
    assert str(unused(1, 2)) == '2'
    assert str(one("abc")) == '3'
    assert str(wide(5)) == '5'
    assert str(other_names(2)) == '6'
    assert str(Cell().first()) == '97'
    assert str(genglue()) == '4'
    assert str(exprs(1)) == '2'


def __main__() -> int:
    test_native()
    return 0
