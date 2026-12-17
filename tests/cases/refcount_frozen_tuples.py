# natpy-test: kind=case expect=run
# summary: refcount-elision Phase 3d over fixed tuples -- a tuple's length is part of its type, so `len(t)` (and a
#   local bound once to it) is a compile-time constant: `t[k]` over `range(..., C)` with C at most the arity is read
#   unchecked (a homogeneous tuple's slot in place), `x = t[k]` borrows the element while the loop never rebinds
#   `t`, and the small constant loops unroll. A constant above the arity keeps CPython's IndexError, after the same
#   effects; a heterogeneous tuple still converts its slot to the join; a tuple holding one object twice, and a
#   tuple rebound inside the loop, behave as in CPython.
# exercises: refcount-elision.md, tuple.md

from __future__ import annotations
from typing import Final
from test_registry import ITestRegistry

N: Final = 5


class Body:
    x: float
    v: float
    m: float

    def __init__(self, x: float, v: float, m: float) -> None:
        self.x = x
        self.v = v
        self.m = m


class Heavy(Body):
    def __init__(self, x: float, v: float, m: float) -> None:
        super().__init__(x, v, m * 2.0)


def pairs(bs: tuple[Body, Body, Body, Body], dt: float, steps: int) -> None:
    n = len(bs)
    for _ in range(steps):
        for i in range(n):
            bi = bs[i]
            for j in range(i + 1, n):
                bj = bs[j]
                d = bi.x - bj.x
                bi.v -= d * bj.m * dt
                bj.v += d * bi.m * dt
        for b in bs:
            b.x += dt * b.v


def total(t: tuple[int, int, int]) -> int:
    s = 0
    for _ in range(2):
        for i in range(len(t)):
            s += t[i] * (i + 1)
    return s


def mixed_mass(t: tuple[Body, Heavy]) -> float:
    m = 0.0
    for _ in range(1):
        for i in range(len(t)):
            b = t[i]
            m += b.m
    return m


def past_arity(t: tuple[Body, Body, Body]) -> None:
    for _ in range(1):
        for i in range(N):
            b = t[i]
            b.v += 1.0


def rebinds(t: tuple[Body, Body], other: tuple[Body, Body]) -> float:
    s = 0.0
    for i in range(2):
        b = t[i]
        s += b.x
        t = other
    return s


def test_tuples() -> None:
    bs = (Body(0.0, 0.0, 1.0), Body(1.0, 0.0, 2.0), Body(3.0, 0.0, 1.0), Body(6.0, 0.0, 0.5))
    pairs(bs, 0.5, 3)
    assert [b.x for b in bs] == [3.28125, 2.435546875, 0.744140625, -1.79296875]
    assert total((1, 2, 3)) == 28
    assert mixed_mass((Body(0.0, 0.0, 1.5), Heavy(0.0, 0.0, 2.0))) == 5.5
    assert rebinds((Body(1.0, 0.0, 1.0), Body(2.0, 0.0, 1.0)), (Body(10.0, 0.0, 1.0), Body(20.0, 0.0, 1.0))) == 21.0


def test_same_object_twice() -> None:
    a = Body(0.0, 0.0, 1.0)
    c = Body(2.0, 0.0, 1.0)
    bs = (a, c, a, c)
    pairs(bs, 0.5, 2)
    assert a.x == -4.0 and c.x == 6.0
    assert a.v == -8.0 and c.v == 8.0


def test_past_arity() -> None:
    t = (Body(0.0, 0.0, 1.0), Body(0.0, 0.0, 1.0), Body(0.0, 0.0, 1.0))
    try:
        past_arity(t)
        assert False, "expected IndexError"
    except IndexError as e:
        assert str(e) == "tuple index out of range"
    assert [b.v for b in t] == [1.0, 1.0, 1.0]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tuples, test_tuples.__name__)
    registry.add_test_method(test_same_object_twice, test_same_object_twice.__name__)
    registry.add_test_method(test_past_arity, test_past_arity.__name__)
