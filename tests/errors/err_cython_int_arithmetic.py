# natpy-test: kind=error expect=error error-stage=check
# summary: native integer conversions that would lose a value are checked: an integer literal
#   outside a native integer slot's range, a negative literal into an unsigned slot, and a 64-bit
#   unsigned value into a Python `int` slot (assignment, argument, return, augmented assignment,
#   display element) without int(), a display literal out of its native element type's range, and a
#   cython.cast between a pointer and a non-integer, a float literal into a native integer slot, an
#   integer literal past int64 outside an unsigned 64-bit slot, a uint64 into a tuple display's int
#   slot, and comparisons of native containers with incompatible ones
# exercises: 01-type-system/primitives.md
# expect-error: integer literal 300 is out of range for 'cython.libc.stdint.uint8_t'; write a value it holds, or cython.cast() to wrap it explicitly
# expect-error: integer literal -1 is out of range for 'cython.libc.stdint.uint32_t'; write a value it holds, or cython.cast() to wrap it explicitly
# expect-error: a 'cython.libc.stdint.uint64_t' value may not fit 'int'; convert it with int(...), which raises OverflowError past 2**63 - 1
# expect-error: integer literal 256 is out of range for 'cython.libc.stdint.uint8_t'; write a value it holds, or cython.cast() to wrap it explicitly
# expect-error: cython.cast converts a pointer only to or from an integer or another pointer, not 'cython.bint'
# expect-error: a float literal cannot initialize the integer type 'cython.libc.stdint.int32_t'; write an integer, or cython.cast() to truncate explicitly
# expect-error: integer literal 99999999999999999999 does not fit a 64-bit 'int'; only a 'cython.libc.stdint.uint64_t' (or another unsigned 64-bit) slot holds it
# expect-error: cannot compare incompatible types 'list[cython.libc.stdint.uint8_t]' and 'list[str]' with '==': their elements hold no value in common
# expect-error: cannot compare incompatible types 'list[cython.libc.stdint.uint8_t]' and 'set[int]' with '==': their elements hold no value in common

import cython
from cython.libc.stdint import int32_t, uint8_t, uint32_t, uint64_t


def takes_int(v: int) -> int:
    return v


def widen(u: uint64_t) -> int:
    return u


def __main__() -> int:
    z: uint8_t = 300
    w: uint32_t = -1
    big: uint64_t = cython.cast(uint64_t, -1)
    as_int: int = big
    total: int = 0
    total += big
    nums: list[int] = [big]
    bytes_: list[uint8_t] = [1, 256]
    flag: cython.bint = True
    p: cython.pointer[uint8_t] = cython.cast(cython.pointer[uint8_t], flag)
    half: int32_t = 1.5
    huge: int = 99999999999999999999
    pair: tuple[int, int] = (big, 1)
    print(bytes_ == ["a", "b"], bytes_ == {1, 2})
    print(z, w, as_int, takes_int(big), widen(big), total, nums, bytes_, p[0], half, huge, pair)
    return 0
