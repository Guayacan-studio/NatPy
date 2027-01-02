# natpy-test: kind=case expect=run
# summary: augmented operators and comparisons over int/float/bool/IntEnum mixes -- `//=` and `%=` with a float on
#   either side, `&`/`|`/`^` of two bools being a bool, an int against a float compared by value past 2**53, and
#   `hash(2) == hash(2.0)` in dicts, sets and boxed values
# exercises: 03-semantics/operators-dunders.md §4, §5, §8

from __future__ import annotations

from enum import IntEnum

from test_registry import ITestRegistry


class Step(IntEnum):
    THREE = 3


class Gauge:
    level: float
    count: int
    on: bool

    def __init__(self) -> None:
        self.level = 7.5
        self.count = 7
        self.on = True


def test_float_augmented_by_int() -> None:
    f = 7.5
    f %= 4
    assert f == 3.5
    g = -7.5
    g %= 4
    assert g == 0.5
    h = 7.5
    h //= 2
    assert h == 3.0
    h += 1
    h **= 2
    assert h == 16.0
    h -= True
    h *= 2
    h /= 4
    assert h == 7.5
    e = 7.5
    e %= Step.THREE
    assert e == 1.5
    e //= True
    assert e == 1.0


def test_int_augmented() -> None:
    n = 17
    n //= 3
    assert n == 5
    n %= -3
    assert n == -1
    n -= Step.THREE
    n *= Step.THREE
    assert n == -12
    n <<= True
    n >>= 2
    assert n == -6
    n **= 2
    assert n == 36
    n &= 6
    n |= 1
    n ^= 3
    assert n == 6


def test_augmented_targets() -> None:
    g = Gauge()
    g.level %= 4
    g.count //= 2
    g.on &= False
    assert g.level == 3.5
    assert g.count == 3
    assert str(g.on) == "False"
    xs = [7.5, -7.5]
    xs[0] //= 2
    xs[1] %= 4
    assert xs == [3.0, 0.5]
    d = {"a": 9.0}
    d["a"] %= 4
    assert d == {"a": 1.0}


def test_bool_logic_is_bool() -> None:
    a = True
    b = False
    assert str(a & b) == "False"
    assert str(a | b) == "True"
    assert str(a ^ b) == "True"
    assert str(a ^ a) == "False"
    assert str(a & 3) == "1"
    c = a | b
    c &= len("x") == 1
    c ^= True
    assert repr(c) == "False"
    assert [a & a, a ^ b] == [True, True]
    assert str([a & a]) == "[True]"


def test_int_against_float() -> None:
    n = 2 ** 53 + 1
    x = 2.0 ** 53
    assert n != x
    assert not n == x
    assert n > x
    assert n >= x
    assert not n <= x
    assert x < n
    assert x <= n
    assert not x >= n
    assert not x == n
    assert -n < -x
    big = 9223372036854775807
    top = 2.0 ** 63
    assert big < top
    assert big != top
    assert not top <= big
    assert -(2 ** 62) * 2 == -top
    nan = float("nan")
    inf = float("inf")
    assert not n == nan
    assert n != nan
    assert not n < nan
    assert not nan <= n
    assert n < inf
    assert -inf < n
    small = 3
    assert small == 3.0
    assert small < 3.5
    assert 2.5 < small
    assert 1 < 1.5 < small
    assert True == 1.0
    assert Step.THREE < 3.5
    assert Step.THREE == 3.0


def under(n: int, x: float) -> list[bool]:
    return [n < 0.5, 0.5 < n, n == 2.0, n < 9007199254740992.0, n < x]


def test_int_against_a_literal() -> None:
    assert under(0, 1.0) == [True, False, False, True, True]
    assert under(2, 1.0) == [False, True, True, True, False]
    assert under(2 ** 53 + 1, 2.0 ** 53) == [False, True, False, False, False]
    assert under(-(2 ** 53) - 1, -(2.0 ** 53)) == [True, False, False, True, True]


def test_int_float_in_containers() -> None:
    n = 2 ** 53 + 1
    x = 2.0 ** 53
    assert n not in [x]
    assert n not in {x}
    assert n - 1 in {x}
    assert x in {n - 1: 1}
    assert (n, 1) > (x, 2)
    assert [n] != [x]
    a: object = n
    b: object = x
    c: object = n - 1
    assert a != b
    assert c == b
    assert hash(c) == hash(b)


def test_number_hashes() -> None:
    assert hash(2) == hash(2.0)
    assert hash(True) == hash(1.0)
    assert hash(-3) == hash(-3.0)
    assert hash((1, 2.0)) == hash((1.0, 2))
    assert hash(0.5) != hash(0.25)
    d = {0.5: "half", 2.0: "two"}
    assert d[2] == "two"
    assert d.get(0.25) is None
    f: float | None = 4.0
    n: int | None = 4
    assert hash((f, 1)) == hash((n, 1))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_float_augmented_by_int, test_float_augmented_by_int.__name__)
    registry.add_test_method(test_int_augmented, test_int_augmented.__name__)
    registry.add_test_method(test_augmented_targets, test_augmented_targets.__name__)
    registry.add_test_method(test_bool_logic_is_bool, test_bool_logic_is_bool.__name__)
    registry.add_test_method(test_int_against_float, test_int_against_float.__name__)
    registry.add_test_method(test_int_against_a_literal, test_int_against_a_literal.__name__)
    registry.add_test_method(test_int_float_in_containers, test_int_float_in_containers.__name__)
    registry.add_test_method(test_number_hashes, test_number_hashes.__name__)
