# natpy-test: kind=native-only expect=run
# summary: refcount-elision Phases 3b/3c over `cython.*` numeric scalars -- with `from cython import double as
#   float` every `float` of the module is a native `double` (IEEE division, no ZeroDivisionError), and a native
#   numeric scalar is as inert as a Python `float`: an n-body pair loop over reference objects with native fields
#   still borrows its elements out of hoisted storage, a `for b in L` loop still freezes, and a `@value_type` with
#   native fields (or a `list[cython.int]`) is plain data whose elements a region may overwrite. Self-checked:
#   `cython` is not importable under CPython, so this cannot be a differential fixture.
# exercises: refcount-elision.md, 01-type-system/primitives.md

from __future__ import annotations

import math
from dataclasses import dataclass

import cython
from cython import double as float
from natpy import value_type


class Body:
    x: float
    vx: float
    mass: float

    def __init__(self, x: float, vx: float, mass: float) -> None:
        self.x = x
        self.vx = vx
        self.mass = mass


@dataclass(frozen=True)
@value_type
class P:
    x: float
    n: cython.int


def advance(bodies: list[Body], dt: float, steps: int) -> None:
    n = len(bodies)
    for _ in range(steps):
        for i in range(n):
            bi = bodies[i]
            for j in range(i + 1, n):
                bj = bodies[j]
                d = bi.x - bj.x
                mag = dt / (d * d * math.sqrt(d * d))
                bi.vx -= d * bj.mass * mag
                bj.vx += d * bi.mass * mag
        for b in bodies:
            b.x += dt * b.vx


def ieee_ratio(xs: list[float]) -> float:
    total = 0.0
    for i in range(len(xs)):
        total += 1.0 / xs[i]
    return total


def bump(ps: list[P]) -> None:
    for i in range(len(ps)):
        p = ps[i]
        ps[i] = P(p.x * 2.0, p.n + 1)


def doubles(ns: list[cython.int]) -> None:
    for i in range(len(ns)):
        ns[i] = ns[i] * 2


def test_advance() -> None:
    bodies = [Body(0.0, 0.0, 1.0), Body(2.0, 0.0, 1.0)]
    advance(bodies, 1.0, 1)
    # d = -2: mag = 1/8; bi.vx = -(-2 * 1 / 8) = 0.25; bj.vx = -0.25; then x += vx.
    assert bodies[0].vx == 0.25 and bodies[1].vx == -0.25
    assert bodies[0].x == 0.25 and bodies[1].x == 1.75


def test_ieee_division() -> None:
    r = ieee_ratio([2.0, 0.0])
    assert math.isinf(r) and r > 0.0


def test_plain_stores() -> None:
    ps = [P(1.5, 1), P(-2.0, 7)]
    bump(ps)
    assert ps[0].x == 3.0 and ps[0].n == 2 and ps[1].x == -4.0 and ps[1].n == 8
    ns: list[cython.int] = [1, 2, 3]
    doubles(ns)
    assert ns[0] == 2 and ns[1] == 4 and ns[2] == 6


def __main__() -> int:
    test_advance()
    test_ieee_division()
    test_plain_stores()
    return 0
