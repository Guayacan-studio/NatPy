# natpy-test: kind=case expect=run
# summary: arithmetic/bitwise/augmented-assignment/division/modulo semantics, value-type and reflected operators
# exercises: operators-dunders.md, division.md, 05-stdlib/scope-triage.md

from __future__ import annotations
from test_registry import ITestRegistry
from dataclasses import dataclass
from natpy import value_type


# ---- arithmetic_deep ----

a: int = 1 + 2 - 3 + 4 - 5 + 6 - 7 + 8 - 9 + 10


def test_arithmetic_deep() -> None:
    assert a == 7
    b: int = 2 + 3 * 4 - 10 // 2 + 5 % 3
    assert b == 2 + 12 - 5 + 2
    assert b == 11
    c: int = (1 + 2) * (3 + 4) - (5 - 2) * (6 - 4) + 8 // 2 * (2 + 2)
    assert c == 21 - 6 + 16
    assert c == 31
    d: int = 2 ** 3 ** 2 - 4 * 2
    assert d == 512 - 8
    assert d == 504
    e: int = -2 ** 2
    assert e == -4
    f: float = 1 + 2.5 * 4 - 3 / 2 + 10 // 3
    assert f == 1 + 10.0 - 1.5 + 3
    assert f == 12.5
    g: int = (1 | 2) & (6 ^ 3) + 1 << 1
    assert g == 0
    h: bool = 1 + 1 == 2 and 3 * 3 > 8 and (not 10 % 3 == 0) or 2 ** 10 == 1024
    assert h
    area: float = 12.0
    if not area == 12.0:
        assert False
    else:
        assert True
    if not not area == 12.0:
        assert True
    else:
        assert False
    countdown: int = 3
    while not countdown == 0:
        countdown = countdown - 1
    assert countdown == 0
    assert not 1 + 1 == 3
    assert not not 1 + 1 == 2
    values: list[int] = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    filtered: list[int] = [v for v in values if not v % 2 == 0 and (v > 1 or v < 0)]
    assert len(filtered) == 4
    assert filtered[0] == 3 and filtered[1] == 5 and (filtered[2] == 7) and (filtered[3] == 9)
    if values[0] == 1 and values[1] == 2 or not values[2] == 99:
        assert True
    else:
        assert False
    i: bool = not not not False
    assert i
    j: bool = not (1 < 2 and 2 < 3 and (not 3 < 1))
    assert not j


# ---- augmented_assignment ----

def test_augmented_assignment() -> None:
    n: int = 3
    n += 2
    assert n == 5
    s: str = 'a'
    s += 'b'
    assert s == 'ab'


# ---- augmented_assignment_inplace_dunder ----
# Regression coverage for known-gaps.md's formerly-tracked "augmented
# assignment never dispatches to a class's own in-place dunder" (checker.cpp
# resolved __iadd__ but emit_source.cpp's emit_aug_assign never consulted
# it, unconditionally lowering `+=` to the __add__/operator+ fallback).

class Accumulator:
    total: int

    def __init__(self, total: int) -> None:
        self.total = total

    def __iadd__(self, other: int) -> Accumulator:
        self.total += other
        return self


class Snapshot:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value

    # Deliberately returns a *different* object -- CPython's `x += y`
    # desugars to `x = x.__iadd__(y)`, always rebinding the target to
    # whatever __iadd__ returns, not assuming it mutated and returned self.
    def __iadd__(self, other: int) -> Snapshot:
        return Snapshot(self.value + other)


def test_augmented_assignment_inplace_dunder() -> None:
    acc: Accumulator = Accumulator(5)
    acc += 3
    assert acc.total == 8
    original: Accumulator = acc
    acc += 10
    assert acc.total == 18
    assert acc is original  # __iadd__ mutated self and returned it

    snap: Snapshot = Snapshot(1)
    first: Snapshot = snap
    snap += 4
    assert snap.value == 5
    assert snap is not first  # __iadd__ returned a fresh object, rebound

    items: list[int] = [1, 2]
    items += [3, 4]
    assert items == [1, 2, 3, 4]


# ---- binop_dunder_dispatch_extended_family ----
# Regression coverage for Div/FloorDiv/Mod/Pow/MatMult (forward, reflected,
# and in-place): these five previously had no dunder mapping at all
# (checker.cpp's dunder_names_for_binop/inplace_dunder_for) -- a user class
# defining e.g. __truediv__ compiled fine under --check but failed at the
# raw C++ backend stage, since `/`/`//`/`%`/`**`/`@` on a class operand fell
# straight through to primitive-only codegen paths. Now dispatched exactly
# like __add__/__iadd__ already were.

class Frac:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __truediv__(self, other: int) -> Frac:
        return Frac(self.n // other)

    def __rtruediv__(self, other: int) -> Frac:
        return Frac(other // self.n)

    def __floordiv__(self, other: int) -> Frac:
        return Frac(self.n // (other * 2))

    def __mod__(self, other: int) -> Frac:
        return Frac(self.n % other)

    def __pow__(self, other: int) -> Frac:
        return Frac(self.n ** other)

    def __rpow__(self, other: int) -> Frac:
        return Frac(other ** self.n)

    def __matmul__(self, other: Frac) -> int:
        return self.n * other.n

    def __itruediv__(self, other: int) -> Frac:
        self.n = self.n // other
        return self

    def __ifloordiv__(self, other: int) -> Frac:
        self.n = self.n // (other * 3)
        return self

    def __imod__(self, other: int) -> Frac:
        self.n = self.n % other
        return self

    def __ipow__(self, other: int) -> Frac:
        self.n = self.n ** other
        return self


def test_binop_dunder_dispatch_extended_family() -> None:
    a: Frac = Frac(20)
    b: Frac = a / 4
    assert b.n == 5

    c: Frac = 100 / Frac(4)
    assert c.n == 25

    d: Frac = a // 2
    assert d.n == 5

    e: Frac = Frac(17) % 5
    assert e.n == 2

    f: Frac = Frac(2) ** 5
    assert f.n == 32

    g: Frac = 2 ** Frac(5)
    assert g.n == 32

    total: int = Frac(3) @ Frac(4)
    assert total == 12

    h: Frac = Frac(20)
    h /= 4
    assert h.n == 5

    k: Frac = Frac(30)
    k //= 5
    assert k.n == 2

    m: Frac = Frac(17)
    m %= 5
    assert m.n == 2

    p: Frac = Frac(2)
    p **= 5
    assert p.n == 32


# ---- division ----

x: int = 5


y: int = 2


res_div: float = x / y


res_floor: int = x // y


def test_division() -> None:
    assert res_div == 2.5
    assert res_floor == 2
    # `//` / `%` / divmod on large int64 operands must stay exact integer
    # arithmetic -- a lossy double round-trip breaks above 2**53.
    big: int = 315537897599999999
    day: int = 86400000000
    assert big // day == 3652058
    assert big % day == 86399999999
    assert (big // day) * day + (big % day) == big
    bdm: tuple[int, int] = divmod(big, day)
    assert bdm[0] == 3652058 and bdm[1] == 86399999999
    assert (-big) // day == -3652059
    assert (-big) % day == 1
    # A subnormal literal stays subnormal, as in Python.
    tiny = 1e-320
    assert tiny > 0.0 and tiny * 1e300 > 0.0


# ---- divmod_builtin ----

d1: tuple[int, int] = divmod(-7, 3)


def test_divmod_builtin() -> None:
    assert d1 == (-7 // 3, -7 % 3)
    assert d1 == (-3, 2)
    d2: tuple[int, int] = divmod(7, -3)
    assert d2 == (7 // -3, 7 % -3)
    assert d2 == (-3, -2)
    d3: tuple[int, int] = divmod(-7, -3)
    assert d3 == (-7 // -3, -7 % -3)
    assert d3 == (2, -1)
    d4: tuple[int, int] = divmod(7, 3)
    assert d4 == (2, 1)
    d5: tuple[float, float] = divmod(-7.5, 3.0)
    assert d5 == (-7.5 // 3.0, -7.5 % 3.0)
    assert d5 == (-3.0, 1.5)
    d6: tuple[float, float] = divmod(-7, 3.0)
    assert d6[0] == -3.0
    assert d6[1] == 2.0
    d7: tuple[float, float] = divmod(7.5, -3)
    assert d7[0] == -3.0
    assert d7[1] == -1.5
    q: int = d4[0]
    r: int = d4[1]
    assert q == 2
    assert r == 1
    # 2-target tuple-unpacking assignment straight off divmod()'s own return
    # (as opposed to an AnnAssign binding the whole tuple, exercised above) --
    # previously rejected at check time ("2 target(s) but 0 value(s)") because
    # divmod()'s resolved tuple type carried no element args at all.
    dq, dr = divmod(17, 5)
    assert dq == 3
    assert dr == 2


# ---- modulo_sign ----

def test_modulo_sign() -> None:
    assert -7 % 3 == 2
    assert 7 % -3 == -2
    assert -7 % -3 == -1
    assert 7 % 3 == 1
    assert -6 % 3 == 0
    assert 6 % -3 == 0
    assert -9 % -3 == 0
    assert -7.5 % 3.0 == 1.5
    assert 7.5 % -3.0 == -1.5
    assert -7.5 % -3.0 == -1.5
    assert 7.5 % 3.0 == 1.5
    assert -7 % 3.0 == 2.0
    assert 7.5 % -3 == -1.5
    a1: int = -7
    b1: int = 3
    assert a1 == a1 // b1 * b1 + a1 % b1
    a2: int = 7
    b2: int = -3
    assert a2 == a2 // b2 * b2 + a2 % b2
    a3: float = -7.5
    b3: float = 3.0
    assert a3 == a3 // b3 * b3 + a3 % b3


# ---- operators_value ----

@dataclass(frozen=True)
@value_type
class Coordinate:
    x: float
    y: float

    def __neg__(self) -> Coordinate:
        return Coordinate(-self.x, -self.y)

    def __pos__(self) -> Coordinate:
        return Coordinate(self.x, self.y)

    def __lt__(self, other: Coordinate) -> bool:
        return self.x + self.y < other.x + other.y


c: Coordinate = Coordinate(1.0, 2.0)


n: Coordinate = -c


p: Coordinate = +c


def test_operators_value() -> None:
    assert n.x == -1.0
    assert n.y == -2.0
    assert p.x == 1.0
    assert p.y == 2.0
    assert Coordinate(1.0, 1.0) < Coordinate(3.0, 3.0)


# ---- reflected_operators ----

class Vector:
    magnitude: int

    def __init__(self, m: int) -> None:
        self.magnitude = m

    def __add__(self, other: int) -> Vector:
        return Vector(self.magnitude + other)

    def __radd__(self, other: int) -> Vector:
        return Vector(other + self.magnitude)


v: Vector = Vector(10)


r1: Vector = v + 5


r2: Vector = 5 + v


def test_reflected_operators() -> None:
    assert r1.magnitude == 15
    assert r2.magnitude == 15


# ---- reference_unary_operators ----

class Counter:
    value: int

    def __init__(self, v: int) -> None:
        self.value = v

    def __neg__(self) -> Counter:
        return Counter(-self.value)

    def __invert__(self) -> Counter:
        return Counter(~self.value)


counter: Counter = Counter(5)


negated: Counter = -counter


inverted: Counter = ~counter


def test_reference_unary_operators() -> None:
    assert negated.value == -5
    assert inverted.value == ~5
    assert inverted.value == -6


# ---- value_reflected_operators ----

@dataclass(frozen=True)
@value_type
class Scale:
    factor: float

    def __add__(self, other: float) -> Scale:
        return Scale(self.factor + other)

    def __radd__(self, other: float) -> Scale:
        return Scale(other + self.factor)

    def __sub__(self, other: float) -> Scale:
        return Scale(self.factor - other)

    def __rsub__(self, other: float) -> Scale:
        return Scale(other - self.factor)

    def __mul__(self, other: float) -> Scale:
        return Scale(self.factor * other)

    def __rmul__(self, other: float) -> Scale:
        return Scale(other * self.factor)


scale_add: Scale = 2.0 + Scale(3.0)


scale_sub: Scale = 2.0 - Scale(3.0)


scale_mul: Scale = 2.0 * Scale(3.0)


def test_value_reflected_operators() -> None:
    assert scale_add.factor == 5.0
    assert scale_sub.factor == -1.0
    assert scale_mul.factor == 6.0
    assert (Scale(3.0) + 2.0).factor == 5.0
    assert (Scale(3.0) - 2.0).factor == 1.0
    assert (Scale(3.0) * 2.0).factor == 6.0


# ---- reference_unary_pos ----

class Signed:
    value: int

    def __init__(self, v: int) -> None:
        self.value = v

    def __pos__(self) -> Signed:
        return Signed(self.value)

    def __neg__(self) -> Signed:
        return Signed(-self.value)


s: Signed = Signed(-4)


sp: Signed = +s


def test_reference_unary_pos() -> None:
    assert sp.value == -4
    sn: Signed = -s
    assert sn.value == 4
    assert (+s).value == -4


# ---- abs_dunder ----

class Magnitude:
    value: int

    def __init__(self, v: int) -> None:
        self.value = v

    def __abs__(self) -> int:
        return abs(self.value)


m1: Magnitude = Magnitude(-7)


m2: Magnitude = Magnitude(7)


def test_abs_dunder() -> None:
    assert abs(m1) == 7
    assert abs(m2) == 7
    assert abs(Magnitude(-100)) == 100


# ---- builtins_numeric ----

def test_builtins_numeric() -> None:
    assert hash(42) == hash(42)
    assert hash('same') == hash('same')
    assert hash(42) != hash(43)
    assert abs(-5) == 5
    assert abs(5) == 5
    assert abs(-3.5) == 3.5
    assert abs(3.5) == 3.5
    assert round(2.5) == 2
    assert round(3.5) == 4
    assert round(2.4) == 2
    assert round(2.6) == 3
    assert round(-2.5) == -2
    assert round(7) == 7
    assert pow(2, 10) == 1024
    assert pow(2.0, 0.5) == 2.0 ** 0.5
    print('numeric builtins ok')


# ---- bitwise_primitive ----

def test_bitwise_primitive() -> None:
    assert (5 & 3) == 1
    assert (5 | 3) == 7
    assert (5 ^ 3) == 6
    assert (1 << 4) == 16
    assert (256 >> 4) == 16


# ---- bitwise_value_type ----

@dataclass(frozen=True)
@value_type
class Bits:
    value: int

    def __and__(self, other: int) -> Bits:
        return Bits(self.value & other)

    def __rand__(self, other: int) -> Bits:
        return Bits(other & self.value)

    def __or__(self, other: int) -> Bits:
        return Bits(self.value | other)

    def __ror__(self, other: int) -> Bits:
        return Bits(other | self.value)

    def __xor__(self, other: int) -> Bits:
        return Bits(self.value ^ other)

    def __rxor__(self, other: int) -> Bits:
        return Bits(other ^ self.value)

    def __lshift__(self, other: int) -> Bits:
        return Bits(self.value << other)

    def __rlshift__(self, other: int) -> Bits:
        return Bits(other << self.value)

    def __rshift__(self, other: int) -> Bits:
        return Bits(self.value >> other)

    def __rrshift__(self, other: int) -> Bits:
        return Bits(other >> self.value)


def test_bitwise_value_type() -> None:
    b: Bits = Bits(5)
    assert (b & 3).value == 1
    assert (3 & b).value == 1
    assert (b | 3).value == 7
    assert (3 | b).value == 7
    assert (b ^ 3).value == 6
    assert (3 ^ b).value == 6
    s: Bits = Bits(1)
    assert (s << 4).value == 16
    assert (4 << s).value == 8
    t: Bits = Bits(256)
    assert (t >> 4).value == 16
    u: Bits = Bits(2)
    assert (16 >> u).value == 4


# ---- bitwise_reference_type ----

class Flags:
    value: int

    def __init__(self, v: int) -> None:
        self.value = v

    def __and__(self, other: int) -> Flags:
        return Flags(self.value & other)

    def __rand__(self, other: int) -> Flags:
        return Flags(other & self.value)

    def __or__(self, other: int) -> Flags:
        return Flags(self.value | other)

    def __ror__(self, other: int) -> Flags:
        return Flags(other | self.value)

    def __xor__(self, other: int) -> Flags:
        return Flags(self.value ^ other)

    def __rxor__(self, other: int) -> Flags:
        return Flags(other ^ self.value)

    def __lshift__(self, other: int) -> Flags:
        return Flags(self.value << other)

    def __rlshift__(self, other: int) -> Flags:
        return Flags(other << self.value)

    def __rshift__(self, other: int) -> Flags:
        return Flags(self.value >> other)

    def __rrshift__(self, other: int) -> Flags:
        return Flags(other >> self.value)


def test_bitwise_reference_type() -> None:
    f: Flags = Flags(5)
    assert (f & 3).value == 1
    assert (3 & f).value == 1
    assert (f | 3).value == 7
    assert (3 | f).value == 7
    assert (f ^ 3).value == 6
    assert (3 ^ f).value == 6
    g: Flags = Flags(1)
    assert (g << 4).value == 16
    assert (4 << g).value == 8
    h: Flags = Flags(256)
    assert (h >> 4).value == 16
    i: Flags = Flags(2)
    assert (16 >> i).value == 4


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_arithmetic_deep, test_arithmetic_deep.__name__)
    registry.add_test_method(test_augmented_assignment, test_augmented_assignment.__name__)
    registry.add_test_method(test_augmented_assignment_inplace_dunder, test_augmented_assignment_inplace_dunder.__name__)
    registry.add_test_method(test_binop_dunder_dispatch_extended_family, test_binop_dunder_dispatch_extended_family.__name__)
    registry.add_test_method(test_division, test_division.__name__)
    registry.add_test_method(test_divmod_builtin, test_divmod_builtin.__name__)
    registry.add_test_method(test_modulo_sign, test_modulo_sign.__name__)
    registry.add_test_method(test_operators_value, test_operators_value.__name__)
    registry.add_test_method(test_reflected_operators, test_reflected_operators.__name__)
    registry.add_test_method(test_reference_unary_operators, test_reference_unary_operators.__name__)
    registry.add_test_method(test_value_reflected_operators, test_value_reflected_operators.__name__)
    registry.add_test_method(test_reference_unary_pos, test_reference_unary_pos.__name__)
    registry.add_test_method(test_abs_dunder, test_abs_dunder.__name__)
    registry.add_test_method(test_builtins_numeric, test_builtins_numeric.__name__)
    registry.add_test_method(test_bitwise_primitive, test_bitwise_primitive.__name__)
    registry.add_test_method(test_bitwise_value_type, test_bitwise_value_type.__name__)
    registry.add_test_method(test_bitwise_reference_type, test_bitwise_reference_type.__name__)
