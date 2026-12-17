# natpy-test: kind=native-only expect=run
# summary: float32 arithmetic in ordinary code -- cython.float mixed with literals and Python
#   ints (which adopt float32) and Python floats (which promote to double, as in C++), augmented
#   assignment, IEEE `/`, Python-signed `%`/`//` on native floats, `**`, native integer arithmetic
#   and bit operations with literals, abs/round/pow/min/max over natives, the math float32
#   overloads (computed as <cmath> does, NaN where the float overload raises a domain error, Python
#   floats still bound to the double overloads, math functions still usable as Callable values), shortest-float32 printing in print/str/repr/
#   f-strings/containers, and a @value_type Vector3F over cython.float used without casts. Edge
#   cases: literals a native type cannot hold do not adopt it, cython.bint promotes like bool, native
#   integers widen with C++'s usual conversions (min/max compare without wrapping), uint64 `//`/`%`/
#   `**` stay in 64 unsigned bits, an int literal binds a native-integer overload, and a float32
#   literal is the double rounded to float. A signed type's minimum as a negative literal keeps its
#   value, shifts have the promoted left operand's type, a literal never adopts cython.long beyond
#   32 bits, and the largest float32 round-trips as a literal.
#   Not CPython-importable (cython.* has no real-Python meaning).
# exercises: 01-type-system/primitives.md, 03-semantics/functions-and-calls.md

import math
from dataclasses import dataclass
from typing import Callable, overload

import cython
from cython.libc.stdint import int8_t, int16_t, int32_t, uint8_t, uint32_t, uint64_t
from natpy import value_type


@dataclass(frozen=True)
@value_type
class Vector3F:
    x: cython.float
    y: cython.float
    z: cython.float

    def __add__(self, other: Vector3F) -> Vector3F:
        return Vector3F(self.x + other.x, self.y + other.y, self.z + other.z)

    def __mul__(self, s: cython.float) -> Vector3F:
        return Vector3F(self.x * s, self.y * s, self.z * s)

    def dot(self, other: Vector3F) -> cython.float:
        return self.x * other.x + self.y * other.y + self.z * other.z

    def length(self) -> cython.float:
        return math.sqrt(self.dot(self))

    def normalized(self) -> Vector3F:
        inv: cython.float = 1.0 / self.length()
        return self * inv


def lerp(a: cython.float, b: cython.float, t: cython.float) -> cython.float:
    return a + (b - a) * t


def widen(x: cython.float, s: float) -> float:
    return x * s


def mixed_arithmetic() -> None:
    x: cython.float = 1.5
    y = x * 2.0 + 1
    assert cython.sizeof(y) == 4
    assert y == 4.0
    y += 0.25
    y -= 1
    y *= 2
    assert y == 6.5
    neg = -x * 2
    assert neg == -3.0
    assert cython.sizeof(neg) == 4
    # A Python float variable promotes, as float * double does in C++.
    s: float = 0.1
    wide = x * s
    assert cython.sizeof(wide) == 8
    assert widen(x, 0.1) == 1.5 * 0.1
    assert lerp(0.0, 10.0, 0.25) == 2.5
    # 0.1f + 0.2f stays float32 end to end: in double it would print 0.30000000000000004.
    a: cython.float = 0.1
    b = a + 0.2
    assert str(b) == "0.3"
    assert b != 0.1 + 0.2


def division_and_modulo() -> None:
    x: cython.float = 7.5
    zero: cython.float = 0.0
    assert x / 2 == 3.75
    assert str(x / zero) == "inf"
    assert str(-x / zero) == "-inf"
    q = x / 2.0
    assert cython.sizeof(q) == 4
    neg: cython.float = -7.5
    assert neg % 2.0 == 0.5
    assert neg // 2.0 == -4.0
    assert x % -2.0 == -0.5
    m = neg % 2
    assert cython.sizeof(m) == 4
    x %= 2
    assert x == 1.5
    x //= 1
    assert x == 1.0
    p = x ** 2
    assert cython.sizeof(p) == 4
    base: cython.float = 1.5
    assert base ** 2 == 2.25
    i: int32_t = 7
    half: cython.float = i / 2
    assert half == 3.5


def native_integers() -> None:
    i: int32_t = 7
    j = i + 1
    assert cython.sizeof(j) == 4
    assert j == 8
    assert -i % 3 == 2
    assert -i // 2 == -4
    u: uint32_t = 0xFFFF
    v: uint32_t = (u & 0xFF) | (1 << 8)
    assert v == 511
    v ^= 0x1
    assert v == 510
    big: int = 5
    wide = i + big
    assert cython.sizeof(wide) == 8
    flags: uint8_t = 3
    assert flags & 1 == 1
    n: uint64_t = 10
    assert n * 3 == 30
    assert i ** 2 == 49


def builtins_over_natives() -> None:
    x: cython.float = -2.75
    i: int32_t = -5
    u: uint32_t = 9
    assert abs(x) == 2.75
    assert cython.sizeof(abs(x)) == 4
    assert abs(i) == 5
    assert abs(u) == 9
    assert round(x) == -3
    assert str(round(x, 1)) == "-2.8"
    assert pow(x, 2) == 7.5625
    assert cython.sizeof(pow(x, 2)) == 4
    assert max(x, 1) == 1.0
    assert cython.sizeof(max(x, 1)) == 4
    s: float = 10.5
    assert min(x, s) == -2.75
    assert cython.sizeof(min(x, s)) == 8
    assert max(i, 3, -9) == 3


def math_overloads() -> None:
    x: cython.float = 2.0
    r = math.sqrt(x)
    assert cython.sizeof(r) == 4
    assert str(r) == "1.4142135"
    assert str(math.sqrt(2.0)) == "1.4142135623730951"
    assert str(math.sqrt(2)) == "1.4142135623730951"
    zero: cython.float = 0.0
    assert math.sin(zero) == 0.0
    assert math.cos(zero) == 1.0
    assert cython.sizeof(math.atan2(x, 1.0)) == 4
    assert cython.sizeof(math.atan2(x, 1.0 + 0.0 * x)) == 4
    d: float = 1.0
    assert cython.sizeof(math.atan2(x, d)) == 8
    assert cython.sizeof(math.pow(x, 3.0)) == 4
    assert math.pow(x, 3.0) == 8.0
    assert math.fabs(-x) == 2.0
    assert math.copysign(x, -1.0) == -2.0
    assert math.fmod(x, 1.5) == 0.5
    assert cython.sizeof(math.log(x)) == 4
    assert math.floor(x * 1.5) == 3
    assert str(math.radians(x)) == "0.034906585"
    # The float32 overloads are <cmath>'s: NaN, not a domain error (functions-and-calls.md §11a).
    root = math.sqrt(x - 3)
    assert cython.sizeof(root) == 4
    assert root != root
    assert math.isnan(math.acos(x))
    try:
        math.sqrt(-1.0)
        assert False
    except ValueError as e:
        assert str(e) == "expected a nonnegative input, got -1.0"
    f: Callable[[float], float] = math.sqrt
    assert f(9.0) == 3.0


def printing() -> None:
    a: cython.float = 0.1
    b = a + 0.2
    assert repr(b) == "0.3"
    assert f"{b}" == "0.3"
    assert f"{b:.3f}" == "0.300"
    assert f"{b:>5}" == "  0.3"
    assert str([b, a]) == "[0.3, 0.1]"
    big = b * 1e20
    assert str(big) == "3e+19"
    third: cython.float = 1.0
    third /= 3
    assert str(third) == "0.33333334"
    print(b, third, -b)


def vectors() -> None:
    v = Vector3F(3.0, 0.0, 4.0)
    assert v.length() == 5.0
    w = v + Vector3F(1, 2, 3) * 2
    assert w == Vector3F(5.0, 4.0, 10.0)
    n = v.normalized()
    assert str(n.x) == "0.6"
    assert str(n.z) == "0.8"
    scale: cython.float = 0.5
    assert (v * scale).dot(Vector3F(2.0, 2.0, 2.0)) == 7.0
    print(n)


@overload
def width(x: int16_t) -> int: ...
@overload
def width(x: int32_t) -> int: ...
def width(x: int16_t | int32_t) -> int:
    return cython.sizeof(x)


def literal_ranges() -> None:
    x: cython.float = 2.0
    big = x * 1e300
    assert cython.sizeof(big) == 8
    assert big == 2e300
    tiny = x * 1e-50
    assert cython.sizeof(tiny) == 8
    assert tiny == 2e-50
    i: int32_t = 7
    j = i + 10000000000
    assert cython.sizeof(j) == 8
    assert j == 10000000007
    u: uint32_t = 5
    assert u + 5000000000 == 5000000005
    assert u - 6 == 4294967295
    assert width(5) == 2


def bint_and_widening() -> None:
    b: cython.bint = True
    assert b + 1 == 2
    assert b * 3 == 3
    s: uint8_t = 1
    i: int32_t = 1000
    t = s + i
    assert t == 1001
    neg: int32_t = -1
    huge: uint32_t = 4000000000
    assert max(neg, huge) == 4000000000
    assert min(neg, huge, 5) == -1
    small: int32_t = 1
    wide: cython.longlong = 1000000000000
    assert small + wide == 1000000000001
    assert cython.sizeof(small + wide) == 8


def uint64_operators() -> None:
    n: uint64_t = cython.cast(uint64_t, -1)
    assert str(n // 2) == "9223372036854775807"
    assert n % 10 == 5
    m: uint64_t = 3
    assert str(m ** 40) == "12157665459056928801"
    q: cython.longlong = 3
    assert q ** 39 == 4052555153018976267


def exact_float32_literals() -> None:
    a: cython.float = 1.000000059604644775390625
    d: float = 1.000000059604644775390625
    b: cython.float = cython.cast(cython.float, d)
    assert a == b


def minimums_shifts_and_limits() -> None:
    a: int16_t = 0
    assert a + -32768 == -32768
    b: int8_t = 1
    assert b * -128 == -128
    assert b - -128 == 129
    c: cython.int = 0
    assert c + -2147483648 == -2147483648
    lowest: int16_t = -32768
    assert lowest == -32768
    i: int32_t = 1
    k: int = 4
    assert cython.sizeof(i << k) == 4
    assert i << k == 16
    n: int32_t = 40
    assert 1 << n == 1099511627776
    s: uint64_t = 3
    assert cython.sizeof(i << s) == 4
    assert i << s == 8
    small: int8_t = 1
    assert cython.sizeof(small << 2) == 4
    l: cython.long = 5
    assert l * 3000000000 == 15000000000
    top: cython.float = 3.4028235e38
    assert str(top) == "3.4028235e+38"
    u: uint64_t = 18
    assert max(u, 5) == 18
    assert min(u, 5) == 5


def __main__() -> int:
    minimums_shifts_and_limits()
    literal_ranges()
    bint_and_widening()
    uint64_operators()
    exact_float32_literals()
    mixed_arithmetic()
    division_and_modulo()
    native_integers()
    builtins_over_natives()
    math_overloads()
    printing()
    vectors()
    return 0
