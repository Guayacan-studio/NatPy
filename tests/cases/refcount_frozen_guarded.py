# natpy-test: kind=case expect=run
# summary: refcount-elision Phase 3d -- a frozen region whose `L[k]` indexes run over `range(..., C)` with C a
#   compile-time constant (an int literal or the module's own `Final` int) tests `C <= len(L)` once on entry and
#   runs an unchecked copy of the loop when it holds, the ordinary checked one when it does not; a small constant
#   range loop in a region is unrolled entirely. A list shorter than C still raises IndexError at the same index,
#   after the same writes, as CPython; a list longer than C is read and written only below C; a local or a
#   parameter named like the constant, or a `Final` bool, is no constant.
# exercises: refcount-elision.md, collections.md

from __future__ import annotations
from dataclasses import dataclass
from typing import Final
from test_registry import ITestRegistry
from natpy import value_type

N: Final = 5
SMALL: Final = 3
FLAG: Final = True


@dataclass(frozen=True)
@value_type
class P:
    x: float
    v: float
    m: float


def pairs(ps: list[P], dt: float, steps: int) -> None:
    for _ in range(steps):
        for i in range(N):
            pi = ps[i]
            vi = pi.v
            for j in range(i + 1, N):
                pj = ps[j]
                d = pi.x - pj.x
                vi -= d * pj.m * dt
                ps[j] = P(pj.x, pj.v + d * pi.m * dt, pj.m)
            ps[i] = P(pi.x, vi, pi.m)
        for k in range(N):
            p = ps[k]
            ps[k] = P(p.x + dt * p.v, p.v, p.m)


def sum_first(xs: list[int]) -> int:
    total = 0
    for _ in range(2):
        for i in range(SMALL):
            total += xs[i]
    return total


def fill_literal(xs: list[int]) -> None:
    for _ in range(1):
        for i in range(4):
            xs[i] = i * 10


def pair_products(xs: list[int]) -> int:
    total = 0
    for _ in range(1):
        for i in range(N):
            for j in range(i + 1, N):
                total += xs[i] * xs[j]
    return total


def shadowed(xs: list[int], N: int) -> int:
    total = 0
    for _ in range(1):
        for i in range(N):
            total += xs[i]
    return total


def bool_bound(xs: list[int]) -> int:
    total = 0
    for _ in range(1):
        for i in range(FLAG):
            total += xs[i]
    return total


def test_long_enough() -> None:
    ps = [P(0.0, 0.0, 1.0), P(1.0, 0.0, 2.0), P(3.0, 0.0, 1.0), P(6.0, 0.0, 0.5), P(10.0, 0.0, 1.0), P(99.0, 7.0, 1.0)]
    pairs(ps, 0.5, 3)
    assert [p.x for p in ps] == [4.5703125, 4.173828125, 3.380859375, 2.19140625, 0.60546875, 99.0]
    assert ps[5] == P(99.0, 7.0, 1.0)
    assert sum_first([1, 2, 3, 100]) == 12
    xs = [0, 0, 0, 0, 7]
    fill_literal(xs)
    assert xs == [0, 10, 20, 30, 7]
    assert pair_products([1, 2, 3, 4, 5, 6]) == 85
    assert shadowed([4, 5, 6], 2) == 9
    assert bool_bound([8, 9]) == 8


def test_too_short() -> None:
    ps = [P(0.0, 0.0, 1.0), P(1.0, 0.0, 2.0), P(3.0, 0.0, 1.0)]
    try:
        pairs(ps, 0.5, 2)
        assert False, "expected IndexError"
    except IndexError as e:
        assert str(e) == "list index out of range"
    # The first pair loop ran over i = 0 and stored ps[1] and ps[2] before reading ps[3].
    assert ps[0] == P(0.0, 0.0, 1.0)
    assert ps[1] == P(1.0, -0.5, 2.0)
    assert ps[2] == P(3.0, -1.5, 1.0)
    try:
        sum_first([1, 2])
        assert False, "expected IndexError"
    except IndexError as e:
        assert str(e) == "list index out of range"
    ys = [0, 0]
    try:
        fill_literal(ys)
        assert False, "expected IndexError"
    except IndexError as e:
        assert str(e) == "list assignment index out of range"
    assert ys == [0, 10]
    try:
        pair_products([1, 2, 3])
        assert False, "expected IndexError"
    except IndexError as e:
        assert str(e) == "list index out of range"
    try:
        shadowed([1], 2)
        assert False, "expected IndexError"
    except IndexError as e:
        assert str(e) == "list index out of range"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_long_enough, test_long_enough.__name__)
    registry.add_test_method(test_too_short, test_too_short.__name__)
