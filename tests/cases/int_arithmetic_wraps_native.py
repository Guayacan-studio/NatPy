# natpy-test: kind=native-only expect=run
# summary: int arithmetic that leaves 64 bits wraps, whatever is known of its operands, and a local that glue or a pointer
#   may store holds anything. A function named `plain_*` is emitted with C++'s own operators, one named `wraps_*` keeps the
#   runtime's (test_local_ints_e2e.py). Native-only: CPython's ints do not wrap, and it runs no glue.
# exercises: 01-type-system/primitives.md §2.6, 04-compiler-internals/operator-ir.md §4
from __future__ import annotations

from collections.abc import Callable
from typing import Final

import cython
from cython.libc.stdint import int8_t, uint64_t

from natpy import __emit_cpp__

MAX: Final = 9223372036854775807
MIN: Final = -9223372036854775807 - 1


def wraps_constants() -> list[int]:
    a = MAX
    b = MIN
    return [a + 1, b - 1, -b, a * 2, b * -1]


def wraps_loop(n: int) -> int:
    x = 1
    i = 0
    while i < n:
        x *= 3
        i += 1
    return x


def ord(c: str) -> int:
    return MAX


def wraps_rebound_builtin() -> int:
    return ord("a") + 1


def wraps_enumerate(xs: list[int], n: int) -> list[int]:
    return [i for i, _ in enumerate(xs, n)]


def wraps_at_most(n: int, m: int) -> int:
    if n <= m:
        return n + 1
    return 0


def wraps_glue() -> int:
    a = 1
    __emit_cpp__("a = INT64_MAX;")
    return a + 1


def wraps_glue_break(n: int) -> int:
    k = 1
    while True:
        k = n
        __emit_cpp__("break;")
        k = 1
    return k + 1


def wraps_glue_in_closure() -> int:
    a = 1

    def f() -> int:
        b = a
        __emit_cpp__("b = INT64_MAX;")
        return b + 1
    return f()


def wraps_address() -> int:
    a = 1
    p: cython.pointer[cython.longlong] = cython.cast(cython.pointer[cython.longlong], cython.address(a))
    p[0] = MAX
    return a + 1


def wraps_native(u: uint64_t, n: int) -> int:
    k: uint64_t = 300
    y: int8_t = cython.cast(int8_t, k)
    z: int = y
    if n < u:
        return n + 1
    return z + 1


def wraps_index(d: list[int], lo: int, hi: int, w: int) -> int:
    best = 0
    for i in range(lo, hi):
        best = max(best, d[i * w + 1])
    return best


def wraps_beside_an_empty_loop(d: list[int], h: int, w: int, n: int) -> int:
    last = 0
    for r in range(h):
        at = r * w
        for c in range(n):
            last = max(last, d[at + c])
        last = at
    return last


def plain_glue_arguments() -> int:
    a = 1
    b = __emit_cpp__[int]("v + 1", v=a)
    return a + (1 if b > 1 else 0)


def check() -> None:
    assert wraps_constants() == [MIN, MAX, MIN, -2, MIN]
    assert wraps_loop(41) == -420491770248316829  # 3**41 modulo 2**64
    assert wraps_loop(40) * 3 == wraps_loop(41)
    assert wraps_rebound_builtin() == MIN
    assert wraps_enumerate([7, 8], MAX) == [MAX, MIN]
    assert wraps_at_most(MAX, MAX) == MIN
    assert wraps_glue() == MIN
    assert wraps_glue_break(MAX) == MIN
    assert wraps_glue_in_closure() == MIN
    assert wraps_address() == MIN
    assert wraps_native(cython.cast(uint64_t, -1), MAX) == MIN and wraps_native(1, 2) == 45
    # 4 * 2**62 wraps to 0: the region's guard fails, and the copy with the checks reads d[1].
    assert wraps_index([3, 8, 5], 4, 5, 4611686018427387904) == 8 and wraps_index([3, 8, 5], 0, 1, MAX) == 8
    # The guard of `d[at + c]` holds, since its loop never runs: `at` still wraps.
    assert wraps_beside_an_empty_loop([1], 3, 4611686018427387904, 0) == MIN
    assert plain_glue_arguments() == 2


def __main__() -> int:
    check()
    print("ok")
    return 0
