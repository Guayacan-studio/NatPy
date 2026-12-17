# natpy-test: kind=native-only expect=run
# summary: a ternary or `or`/`and` chain mixing a native scalar with a Python number or another native
#   scalar keeps every branch's value: a literal the native branch holds takes its type (float32 code
#   stays float32), a Python float next to cython.double is the same double, a float32 next to a Python
#   float value widens to float, two integers meet in the wider one or, across signedness, in a Python
#   int (never C++'s unsigned conversion), and a 64-bit unsigned one next to a signed value, or an integer
#   next to a float, is an `object` holding the branch as it is. Into a number slot (return, annotated
#   local, argument, field) each branch converts to the slot. `x or 9.0` returns the operand, never a bool.
#   Pointer differences stay cython.size_t.
# exercises: 01-type-system/primitives.md

from __future__ import annotations

from dataclasses import dataclass

import cython
from cython.libc.stdint import int8_t, int32_t, uint8_t, uint32_t, uint64_t


def clamp(x: cython.double) -> cython.double:
    return x if x < 1.0 else 1.0


def clamp32(x: cython.float) -> cython.float:
    return x if x < 1.0 else 1.0


def pick_int(c: bool, i: int32_t, u: uint32_t) -> int:
    return i if c else u


def takes_double(v: cython.double) -> cython.double:
    return v * 2.0


@dataclass
class Holder:
    value: cython.float


def ternaries() -> None:
    assert clamp(0.5) == 0.5
    assert clamp(3.0) == 1.0
    assert clamp32(cython.cast(cython.float, 0.25)) == 0.25
    assert clamp32(cython.cast(cython.float, 7.0)) == 1.0
    f: cython.float = 0.25
    stays32 = f if f > 1.0 else 2.0
    assert cython.sizeof(stays32) == 4 and stays32 == 2.0
    y: float = 0.1
    widened = f if f > 1.0 else y
    assert cython.sizeof(widened) == 8 and widened == y
    d: cython.double = 1.5
    same_double = d if d > 2.0 else y
    assert cython.sizeof(same_double) == 8 and same_double == y
    i: int32_t = -3
    small: int8_t = 4
    wide = i if i > 0 else small
    assert cython.sizeof(wide) == 4 and wide == 4
    u: uint32_t = 7
    # C++'s usual conversions would make -3 an unsigned 4294967293: the join is a Python int.
    signed_or_unsigned = i if i < 0 else u
    assert signed_or_unsigned == -3
    assert pick_int(True, i, u) == -3
    assert pick_int(False, i, u) == 7
    big: uint64_t = cython.cast(uint64_t, -1)
    held = big if i < 0 else i
    assert str(held) == "18446744073709551615"
    lit = i if i > 0 else 100
    assert cython.sizeof(lit) == 4 and lit == 100
    byte: uint8_t = 200
    by_literal = byte if byte > 250 else 3
    assert cython.sizeof(by_literal) == 1 and by_literal == 3
    # An integer next to a float is an `object` holding the branch's own value.
    mixed = i if i > 0 else 2.5
    assert str(mixed) == "2.5"
    into_slot: cython.double = i if i > 0 else 2.5
    assert into_slot == 2.5
    assert takes_double(i if i < 0 else 0.5) == -6.0
    h = Holder(f if f > 0.0 else 3.0)
    h.value = 9.0 if f > 1.0 else f
    assert h.value == 0.25


def boolops() -> None:
    zero: cython.double = 0.0
    assert (zero or 9.0) == 9.0
    some: cython.double = 4.0
    assert (some or 9.0) == 4.0
    none32: int32_t = 0
    assert (none32 or 4) == 4
    assert (none32 and 4) == 0
    f: cython.float = 0.0
    stays32 = f or 0.5
    assert cython.sizeof(stays32) == 4 and stays32 == 0.5
    u: uint32_t = 0
    neg: int32_t = -1
    assert (u or neg) == -1
    r: cython.double = zero or some or 1.0
    assert r == 4.0


def pointers() -> None:
    values: list[int32_t] = [1, 2, 3, 4]
    p: cython.pointer[int32_t] = cython.cast(cython.pointer[int32_t], values.buffer_info()[0])
    q: cython.pointer[int32_t] = p + 3
    q = 1 + q - 1
    n: cython.size_t = q - p
    assert n == 3 and q[0] == 4


def __main__() -> int:
    ternaries()
    boolops()
    pointers()
    return 0
