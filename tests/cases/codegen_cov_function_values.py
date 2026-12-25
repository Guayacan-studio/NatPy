# natpy-test: kind=case expect=run
# summary: functions, lambdas, bound and static methods as values wherever a value goes: locals, tuples, containers,
#   fields, module variables, returns, ternaries, `or`, walruses, loop targets and chained assignments
# exercises: 03-semantics/functions-and-calls.md, 03-semantics/control-flow.md §2
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from test_registry import ITestRegistry


def inc(n: int) -> int:
    return n + 1


def dec(n: int) -> int:
    return n - 1


def show(f: Callable[[int], int]) -> int:
    return f(10)


def pick(up: bool) -> Callable[[int], int]:
    if up:
        return inc
    return lambda n: n * 3


def either(up: bool) -> Callable[[int], int]:
    return inc if up else dec


@dataclass
class Ops:
    f: Callable[[int], int]
    g: Callable[[int], int] | None = None


class Holder:
    f: Callable[[int], int]
    fs: list[Callable[[int], int]]

    def __init__(self, f: Callable[[int], int]) -> None:
        self.f = f
        self.fs = [f, inc]

    def method(self, n: int) -> int:
        return n + 100

    @staticmethod
    def st(n: int) -> int:
        return n + 200


handlers: dict[str, Callable[[int], int]] = {"inc": inc, "dec": dec, "lam": lambda n: n * 5}
table: list[Callable[[int], int]] = [inc, dec]


def keep(out: list[str], *parts: object) -> None:
    out.append(" ".join([str(p) for p in parts]))


def everywhere() -> list[str]:
    out: list[str] = []
    f = inc
    g = lambda n: n * 2
    a, b = inc, dec
    c, d = (lambda n: n + 7), 3
    h = Holder(inc)
    h.f = dec
    h.fs[0] = dec
    h.fs.append(lambda n: n * 9)
    h.fs.append(h.method)
    h.fs += [Holder.st]
    k: Callable[[int], int] | None = None
    keep(out, k is None)
    k = inc
    if k is not None:
        keep(out, k(1))
    keep(out, f(1), g(1), a(1), b(1), c(1), d)
    keep(out, [q(1) for q in h.fs], h.f(1), show(inc), show(lambda n: n), show(h.method), show(Holder.st), show(pick(True)), show(pick(False)))
    keep(out, either(True)(1), either(False)(1), handlers["lam"](2), table[1](2), (inc if d > 2 else dec)(1))
    t = (inc, 1)
    keep(out, t[0](1), t[1])
    o = Ops(inc)
    p = Ops(lambda n: n, dec)
    keep(out, o.f(1), o.g is None, p.f(1), p.g(1) if p.g is not None else 0)
    m = {1: inc, 2: dec}
    keep(out, m[1](1), len({inc, dec}), inc is inc, inc == dec, inc in table, f is inc)
    fs = [inc, dec]
    fs[0], fs[1] = fs[1], fs[0]
    keep(out, fs[0](1), sorted([3, 1], key=dec), max([1, 2], key=lambda v: -v), list(map(inc, [1])), math.sqrt(4))
    for q in (inc, dec):
        keep(out, q(1))
    for q in [inc, dec]:
        keep(out, q(1))
    z = [inc] * 2
    keep(out, z[1](1), bool(inc))
    r = inc or dec
    keep(out, r(1), (lambda: 5)(), not inc)
    if (w := inc) is not None:
        keep(out, w(1))
    e = [(inc, 1), (dec, 2)]
    for fn, v in e:
        keep(out, fn(v))
    u = v2 = inc
    keep(out, u(1), v2(2))
    return out


def test_function_values() -> None:
    assert everywhere() == [
        'True',
        '2',
        '2 2 2 0 8 3',
        '[0, 2, 9, 101, 201] 0 11 10 110 210 11 30',
        '2 0 10 1 2',
        '2 1',
        '2 True 1 0',
        '2 2 True False True True',
        '0 [1, 3] 1 [2] 2.0',
        '2',
        '0',
        '2',
        '0',
        '2 True',
        '2 5 False',
        '2',
        '2',
        '1',
        '2 3',
    ]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_function_values, test_function_values.__name__)
