# natpy-test: kind=case expect=run
# summary: refcount-elision Phase 3f -- the arithmetic of an index that a region's entry guard covers is C++'s own in the
#   copy where the guard holds, and the wrapping runtime's in the other. A function named `boxed_*` has no wrapping
#   operation in the first copy and one at least in the second; one named `kept_*` keeps one wherever it computes
#   (test_index_arithmetic_e2e.py). An index out of range, or whose product leaves 64 bits, still raises IndexError at the
#   same element, after the same stores.
# exercises: 04-compiler-internals/refcount-elision.md, 04-compiler-internals/operator-ir.md §4
from __future__ import annotations

from array import array
from typing import Final

from test_registry import ITestRegistry

HUGE: Final = 4611686018427387904  # 2**62


class Grid:
    cells: list[int]
    pitch: int

    def __init__(self, cells: list[int], pitch: int) -> None:
        self.cells = cells
        self.pitch = pitch

    def boxed_field(self, h: int, w: int) -> int:
        best = 0
        for r in range(h):
            for c in range(w):
                best = max(best, self.cells[r * self.pitch + c])
        return best


# ---- covered by the guard ----


def boxed_one(d: list[int], n: int, k: int) -> int:
    best = 0
    for i in range(n):
        best = max(best, d[i * 12 + k])
    return best


def boxed_left(d: list[int], n: int, w: int, base: int) -> int:
    best = 0
    for i in range(n):
        best = max(best, d[base + w * i])
    return best


def boxed_stencil(x: list[int], y: list[int], h: int, w: int) -> None:
    for r in range(1, h):
        for c in range(w):
            y[r * w + c] = max(x[(r - 1) * w + c], x[r * w + c])


def boxed_mirror(d: list[int], n: int) -> int:
    best = 0
    for i in range(n):
        best = max(best, d[n - 1 - i])
    return best


def boxed_negated(d: list[int], n: int, k: int) -> int:
    best = 0
    for i in range(n):
        best = max(best, d[-i + k])
        best = max(best, d[-(i - k)])
        best = max(best, d[+(k - i)])
    return best


def boxed_bounds(d: list[int], lo: int, hi: int, k: int) -> int:
    best = 0
    for i in range(lo, hi):
        best = max(best, d[i - k])
    return best


def boxed_same_variable(d: list[int], n: int, k: int) -> int:
    best = 0
    for i in range(n):
        best = max(best, d[i * k + i])
    return best


def boxed_three(d: list[int], a: int, b: int, c: int) -> int:
    best = 0
    for i in range(a):
        for j in range(b):
            for k in range(c):
                best = max(best, d[(i * b + j) * c + k])
    return best


def boxed_while(d: list[int], n: int, k: int) -> int:
    best = 0
    left = 2
    while left > 0:
        left -= 1
        for i in range(n):
            best = max(best, d[i * k + 1])
    return best


def boxed_conditional(d: list[int], n: int, w: int, flag: bool) -> int:
    best = 0
    for i in range(n):
        if flag:
            best = max(best, d[i * w + 1])
    return best


def boxed_invariant(d: list[int], n: int, k: int) -> int:
    best = 0
    for _ in range(n):
        best = max(best, d[k * 2 + 1])
    return best


def boxed_bytes(out: bytearray, data: bytes, h: int, w: int) -> None:
    for r in range(h):
        for c in range(w):
            out[r * w + c] = data[(h - 1 - r) * w + c]


def boxed_array(out: array[float], src: array[float], h: int, w: int) -> None:
    for r in range(h):
        for c in range(w):
            out[r * w + c] = src[r * w + (w - 1 - c)]


# ---- kept on the runtime's ----


def kept_augmented(d: list[int], n: int, w: int) -> None:
    for i in range(n):
        d[i * w + 1] += 5


def kept_square(d: list[int], n: int) -> int:
    best = 0
    for i in range(n):
        best = max(best, d[i * i])
    return best


def kept_product(d: list[int], n: int, m: int) -> int:
    best = 0
    for i in range(n):
        for j in range(m):
            best = max(best, d[(i + 1) * (j + 1)])
    return best


def kept_changed(d: list[int], n: int, k: int) -> int:
    best = 0
    for i in range(n):
        best = max(best, d[i + k])
        k += 1
    return best


def kept_rebound_target(d: list[int], n: int, k: int) -> int:
    best = 0
    for i in range(n):
        best = max(best, d[i * k])
        i += k
        best = max(best, i)
    return best


def kept_value(d: list[int], n: int, w: int) -> int:
    last = 0
    for i in range(n):
        last = max(d[i * w + 1], i * w + 1)
    return last


def kept_local(d: list[int], h: int, w: int, n: int) -> int:
    best = 0
    for r in range(h):
        at = r * w
        for c in range(n):
            best = max(best, d[at + c])
        best = max(best, at)
    return best


def kept_else(d: list[int], n: int, w: int) -> int:
    best = 0
    i = 0
    for _ in range(2):
        for i in range(n):
            best += 1
        else:
            best = max(best, d[i * w])
    return best


def kept_too_many(d: list[int], n: int, k: int) -> int:
    s = 0
    for i in range(n):
        s ^= d[i * k] ^ d[i * k + 1] ^ d[i * k + 2] ^ d[i * k + 3] ^ d[i * k + 4] ^ d[i * k + 5]
        s ^= d[i * k + 6] ^ d[i * k + 7] ^ d[i * k + 8] ^ d[i * k + 9]
    return s


# ---- checks ----


def raises_one(d: list[int], n: int, k: int) -> bool:
    try:
        boxed_one(d, n, k)
    except IndexError:
        return True
    return False


def stencil_until_error(h: int, w: int, size: int) -> list[int]:
    y = [0] * size
    try:
        boxed_stencil([i + 1 for i in range(6)], y, h, w)
    except IndexError:
        y.append(-1)
    return y


def test_guard_holds() -> None:
    d = [i * 7 % 31 for i in range(64)]
    assert boxed_one(d, 5, 3) == max(d[i * 12 + 3] for i in range(5))
    assert boxed_left(d, 5, 9, 2) == max(d[2 + 9 * i] for i in range(5))
    assert stencil_until_error(2, 3, 6) == [0, 0, 0, 4, 5, 6]
    assert boxed_mirror(d, 9) == max(d[:9])
    assert boxed_negated(d, 4, 10) == max(d[7:11])
    assert boxed_bounds(d, 5, 9, 4) == max(d[1:5])
    assert boxed_same_variable(d, 4, 5) == max(d[0], d[6], d[12], d[18])
    assert boxed_three(d, 2, 3, 4) == max(d[:24])
    assert boxed_while(d, 4, 3) == max(d[1], d[4], d[7], d[10])
    assert boxed_conditional(d, 4, 3, True) == max(d[1], d[4], d[7], d[10])
    assert boxed_invariant(d, 2, 4) == d[9]
    e = [0] * 8
    kept_augmented(e, 3, 3)
    assert e == [0, 5, 0, 0, 5, 0, 0, 5]
    assert Grid(d, 8).boxed_field(3, 4) == max(max(d[0:4]), max(d[8:12]), max(d[16:20]))
    out = bytearray(6)
    boxed_bytes(out, bytes([1, 2, 3, 4, 5, 6]), 2, 3)
    assert list(out) == [4, 5, 6, 1, 2, 3]
    fs = array("d", [0.0] * 4)
    boxed_array(fs, array("d", [1.0, 2.0, 3.0, 4.0]), 2, 2)
    assert fs.tolist() == [2.0, 1.0, 4.0, 3.0]


def test_guard_fails() -> None:
    d = [1] * 20
    assert raises_one(d, 3, 0)
    assert raises_one(d, 1, 20)
    assert raises_one(d, 1, -21)
    assert boxed_one(d, 1, -3) == 1  # a negative index counts from the end
    assert raises_one(d, 2, 9223372036854775807)
    # The third row does not fit: what comes before it is stored.
    assert stencil_until_error(3, 3, 6) == [0, 0, 0, 4, 5, 6, -1]
    assert stencil_until_error(2, 3, 5) == [0, 0, 0, 4, 5, -1]
    # r * w leaves 64 bits at r == 2, where it wraps to -2**63: out of range as well.
    failed = 0
    for w in (HUGE, HUGE + 1, -HUGE - 1):
        try:
            boxed_left(d, 3, w, 1)
        except IndexError:
            failed += 1
        try:
            boxed_conditional(d, 3, w, True)
        except IndexError:
            failed += 1
    assert failed == 6


def test_no_point_reached() -> None:
    d = [1, 2, 3]
    # Where no loop runs, or nothing reads the index, no product is computed: nothing raises.
    assert boxed_one(d, 0, 9223372036854775807) == 0
    assert boxed_three(d, 3, 0, HUGE) == 0 and boxed_three(d, 3, 2, 0) == 0
    assert boxed_conditional(d, 3, HUGE, False) == 0
    assert boxed_bounds(d, 9223372036854775807, -5, -9) == 0
    # `at = r * w` runs although the loop that reads it does not.
    assert kept_local(d, 2, HUGE, 0) == HUGE


def test_kept() -> None:
    d = [i * 5 % 17 for i in range(40)]
    assert kept_square(d, 6) == max(d[i * i] for i in range(6))
    assert kept_product(d, 3, 4) == max(d[(i + 1) * (j + 1)] for i in range(3) for j in range(4))
    assert kept_changed(d, 5, 2) == max(d[2], d[4], d[6], d[8], d[10])
    assert kept_rebound_target(d, 3, 4) == max(d[0], d[4], d[8], 6)
    assert kept_value(d, 3, 10) == max(d[21], 21)
    assert kept_local(d, 3, 5, 5) == max(max(d[:15]), 10)
    assert kept_else(d, 3, 4) == max(max(3, d[8]) + 3, d[8])
    assert kept_too_many(d, 2, 10) == kept_too_many(d + [0], 2, 10)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_guard_holds, "refcount_frozen_index_arithmetic::guard_holds")
    registry.add_test_method(test_guard_fails, "refcount_frozen_index_arithmetic::guard_fails")
    registry.add_test_method(test_no_point_reached, "refcount_frozen_index_arithmetic::no_point_reached")
    registry.add_test_method(test_kept, "refcount_frozen_index_arithmetic::kept")
