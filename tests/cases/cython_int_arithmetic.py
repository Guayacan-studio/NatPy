# natpy-test: kind=native-only expect=run
# summary: native integer arithmetic (primitives.md §2.6) -- comparisons across signedness by
#   value (std::cmp_*), signed overflow wrapping, shifts past the width or by a negative count,
#   unary -/~ and abs() promoted like C++, integer `/` as a double, Python ints narrowed into a
#   native slot, native integers as list/str indexes (an unsigned one past int64 raises
#   IndexError), containers and dict/set keys of native integers, exact f-string formatting of
#   uint64 values, and divmod() over native integers. Membership and count() on native containers,
#   tuple comparisons and cython.char comparisons go by value; displays convert their elements to a
#   native element type; sorted/min/max/sort and comparison with a list literal work on native
#   lists; the int64 minimum // -1 wraps; bint // int is an int; native integers are bytearray keys
#   and slice bounds. cython.long computes in its own width in either operand order; displays reach
#   native element types through arguments, optionals, extend/+= and nesting; lists and sets of
#   different numeric element types compare by value; nested tuples and NaN compare as in Python;
#   float needles and tuple keys look up by value; literals past int64 fit uint64 slots exactly; a
#   generic body wraps on native integers; `/` and `**` of native integers kept as a float raise
#   ZeroDivisionError, which their callers may catch. Not CPython-importable (cython.* has no real-Python
#   meaning).
# exercises: 01-type-system/primitives.md

import cython
from typing import Protocol

from cython.libc.stdint import int8_t, int16_t, int32_t, int64_t, uint8_t, uint16_t, uint32_t, uint64_t


def comparisons() -> None:
    i: int32_t = -5
    u: uint32_t = 3
    assert i < u
    assert u > i
    assert not (i == u)
    assert i != u
    big: uint64_t = cython.cast(uint64_t, -1)
    assert big > 0
    assert not (big == -1)
    assert big != -1
    neg: int = -1
    assert u > neg
    assert neg < big
    small: int8_t = -1
    byte: uint8_t = 255
    assert small < byte
    assert max(i, u) == 3
    assert min(i, u) == -5
    xs = [1, 2, 3]
    assert len(xs) == u
    assert len(xs) > i


def wrapping_arithmetic() -> None:
    top: int32_t = 2147483647
    assert top + 1 == -2147483648
    low: int32_t = -2147483648
    assert low - 1 == 2147483647
    assert -low == -2147483648
    half: int32_t = 65536
    assert half * half == 0
    wide: int64_t = 9223372036854775807
    assert wide + 1 == -9223372036854775807 - 1
    acc: int32_t = 2147483647
    acc += 1
    assert acc == -2147483648
    u: uint32_t = 5
    assert u - 6 == 4294967295
    assert u * -1 == -5
    a: int16_t = 300
    b: int16_t = 200
    assert a * b == 60000
    assert cython.sizeof(a * b) == 4
    stored: int16_t = a * b
    assert stored == -5536


def shifts() -> None:
    one: int32_t = 1
    assert one << 31 == -2147483648
    assert one << 32 == 0
    assert one << 40 == 0
    minus: int32_t = -8
    assert minus >> 1 == -4
    assert minus >> 40 == -1
    assert one >> 40 == 0
    n: int32_t = 40
    assert 1 << n == 1099511627776
    count: int = -1
    try:
        print(one << count)
        assert False
    except ValueError as e:
        assert str(e) == "negative shift count"
    flags: uint8_t = 1
    assert cython.sizeof(flags << 4) == 4
    assert flags << 9 == 512


def unary_and_abs() -> None:
    b: uint8_t = 250
    assert -b == -250
    assert ~b == -251
    assert cython.sizeof(-b) == 4
    c: int8_t = -128
    assert abs(c) == 128
    assert -c == 128
    m: int32_t = -2147483648
    assert abs(m) == -2147483648
    u: uint32_t = 7
    assert -u == 4294967289
    t: cython.bint = True
    assert -t == -1
    assert abs(t) == 1


def division() -> None:
    h: int32_t = 7
    assert h / 2 == 3.5
    assert cython.sizeof(h / 2) == 8
    n: uint32_t = 16777217
    assert n / 1 == 16777217.0
    assert h // 2 == 3
    assert h % -3 == -2
    hq, hr = divmod(h, 2)
    assert hq == 3 and hr == 1
    neg: int32_t = -7
    nq, nr = divmod(neg, 2)
    assert nq == -4 and nr == 1
    q, r = divmod(n, 10)
    assert q == 1677721
    assert r == 7
    zero: int32_t = 0
    try:
        print(h / zero)
        assert False
    except ZeroDivisionError:
        pass


def conversions() -> None:
    x: int = 300
    y: uint8_t = x
    assert y == 44
    z: uint8_t = 255
    assert z == 255
    w: int8_t = -128
    assert w == -128
    big: uint64_t = cython.cast(uint64_t, -1)
    try:
        print(int(big))
        assert False
    except OverflowError:
        pass
    fits: uint32_t = 4000000000
    as_int: int = fits
    assert as_int == 4000000000


def indexes_and_containers() -> None:
    xs = [10, 20, 30]
    k: uint32_t = 2
    assert xs[k] == 30
    j: int8_t = -1
    assert xs[j] == 30
    xs[k] = 33
    assert xs == [10, 20, 33]
    word = "abc"
    assert word[k] == "c"
    huge: uint64_t = cython.cast(uint64_t, -1)
    try:
        print(xs[huge])
        assert False
    except IndexError:
        pass
    vals: list[uint8_t] = [200, 100]
    vals.append(k)
    assert vals.count(200) == 1
    assert vals.index(100) == 1
    total: uint32_t = 0
    for v in vals:
        total += v
    assert total == 302
    seen: set[uint16_t] = set()
    seen.add(7)
    seen.add(7)
    assert len(seen) == 1
    names: dict[uint32_t, str] = {}
    names[k] = "two"
    assert names[k] == "two"
    assert hash(k) == hash(2)


def formatting() -> None:
    big: uint64_t = cython.cast(uint64_t, -1)
    assert f"{big}" == "18446744073709551615"
    assert f"{big:x}" == "ffffffffffffffff"
    assert f"{big:,}" == "18,446,744,073,709,551,615"
    assert str(big) == "18446744073709551615"
    small: int8_t = -5
    assert f"{small:+}" == "-5"
    assert f"{small}" == "-5"
    print(big, small)


def by_value_everywhere() -> None:
    vals: list[uint8_t] = [200, 3, 100]
    x: int = 456
    assert not (x in vals)
    assert not (456 in vals)
    assert not (-56 in vals)
    assert 200 in vals
    assert vals.count(x) == 0
    ws: list[uint32_t] = [4294967295]
    assert not (-1 in ws)
    table: dict[uint8_t, str] = {200: "a"}
    assert not (x in table)
    assert 200 in table
    i: int32_t = -5
    u: uint32_t = 3
    assert (i,) < (u,)
    assert not ((i, 0) == (u, 0))
    big: uint64_t = cython.cast(uint64_t, -1)
    m: int = -1
    assert not ((big, 1) == (m, 1))
    c: cython.char = 65
    assert c > u
    size: cython.size_t = 70
    assert c < size


def native_lists() -> None:
    n: int = 300
    wrapped: list[uint8_t] = [n, 2]
    assert wrapped == [44, 2]
    i: int32_t = 5
    small: set[uint8_t] = {i}
    assert 5 in small
    vals: list[uint8_t] = [200, 3, 100]
    assert sorted(vals) == [3, 100, 200]
    assert min(vals) == 3
    assert max(vals) == 200
    vals.sort()
    assert vals == [3, 100, 200]
    assert vals != [1]
    signed: list[int32_t] = [5, -2]
    assert sorted(signed) == [-2, 5]
    assert max(signed) == 5


def edges() -> None:
    lo: int64_t = cython.cast(int64_t, -9223372036854775807) - 1
    assert lo // -1 == lo
    assert lo % -1 == 0
    q, r = divmod(lo, -1)
    assert q == lo and r == 0
    t: cython.bint = True
    assert t // 1 == 1
    assert str(t // 1) == "1"
    k: uint32_t = 1
    raw = bytearray(b"abc")
    raw[k] = 65
    assert raw == bytearray(b"aAc")
    xs = [1, 2, 3]
    assert xs[k:] == [2, 3]
    assert xs[:k] == [1]


def _sum_u8(xs: list[uint8_t]) -> int:
    total: int = 0
    for x in xs:
        total += x
    return total


class _Addable(Protocol):
    def __add__(self, other: _Addable) -> _Addable: ...


def _twice[T: _Addable](a: T) -> T:
    return a + a


def round_two() -> None:
    # cython.long is 64 bits on LP64 and 32 on Windows: either way `int` meets it in its own width,
    # in both operand orders.
    n: int = 5000000000
    l: cython.long = n
    i: cython.int = 1
    j: int32_t = 1
    stored: int = 5000000000 if cython.sizeof(l) == 8 else 705032704
    assert l == stored
    assert l + i == stored + 1
    assert i + l == stored + 1
    assert j * l == stored
    assert i - l == 1 - stored
    assert _sum_u8([1, 2]) == 3
    maybe: list[uint8_t] | None = [3]
    assert maybe is not None and maybe[0] == 3
    grow: list[uint8_t] = [1]
    grow.extend([7])
    grow += [9]
    assert grow == [1, 7, 9]
    nested: list[list[uint8_t]] = [[1, 2]]
    assert nested[0][1] == 2
    sz: cython.size_t = 2
    u32: uint32_t = 7
    i8: int8_t = -1
    widened: list[int] = [sz]
    assert widened == [2]
    as_float: list[float] = [u32, i8]
    assert as_float == [7.0, -1.0]
    vals: list[uint8_t] = [44, 3]
    big: int = 300
    assert not (vals == [big, 3])
    assert vals != [300, 3]
    assert vals == [44, 3]
    assert vals < [45, 0]
    signed: list[int8_t] = [-1]
    assert signed < [0]
    small: set[uint8_t] = {1, 2}
    assert small == {1, 2}
    assert small != {1, 258}
    u: uint32_t = 3
    k: int32_t = -5
    three: int32_t = 3
    assert ((u, 1), 2) > ((k, 1), 2)
    assert ((u, 1), u) == ((three, 1), three)
    nan: float = float("nan")
    assert not ((u, nan) > (three, 1.0))
    keys: dict[uint8_t, int] = {44: 1}
    f: float = 300.0
    assert not (f in keys)
    pairs: set[tuple[uint32_t, int]] = {(1, 2)}
    huge: int = 4294967297
    assert not ((huge, 2) in pairs)
    top: uint64_t = 18446744073709551615
    assert top == 18446744073709551615
    lowest: int64_t = -9223372036854775808
    assert lowest == -9223372036854775807 - 1
    m1: int = -1
    assert not (top in (m1, 2))
    edge: int32_t = 2147483647
    assert _twice(edge) == -2
    xs = [1, 2, 3]
    assert xs[sz:] == [3]


def _ratio(a: cython.int, b: cython.int) -> float:
    return a / b


def _power(a: cython.int, b: float) -> float:
    return a**b


def native_ints_in_float_arithmetic() -> None:
    three: cython.int = 3
    zero: cython.int = 0
    assert _ratio(three, 2) == 1.5
    assert _power(three, 2.0) == 9.0
    raised = 0
    try:
        _ratio(three, zero)
    except ZeroDivisionError:
        raised += 1
    try:
        _power(zero, -1.0)
    except ZeroDivisionError:
        raised += 1
    assert raised == 2


def __main__() -> int:
    native_ints_in_float_arithmetic()
    round_two()
    by_value_everywhere()
    native_lists()
    edges()
    comparisons()
    wrapping_arithmetic()
    shifts()
    unary_and_abs()
    division()
    conversions()
    indexes_and_containers()
    formatting()
    return 0
