# natpy-test: kind=case expect=run
# summary: what Python evaluates first shows: signed and folded literals, division by a literal zero, folds over
#   comprehensions, reads of fields a later operand rebinds, narrowed chains, receivers that are new objects, calls
#   of callable objects, 33 clauses
# exercises: 03-semantics/operators-dunders.md, 04-compiler-internals/ownership-ir.md §4
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


LOG: list[str] = []


def say[T](s: str, v: T) -> T:
    LOG.append(s)
    return v


def boom(s: str) -> int:
    raise ValueError(s)


class Part:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __add__(self, o: Part) -> Part:
        LOG.append("add")
        return Part(self.n + o.n)

    def both(self, xs: list[int], b: int) -> str:
        return f"{self.n} {xs} {b}"

    def one(self, xs: list[int]) -> str:
        return f"{self.n} {xs}"


class Hold:
    xs: list[int]
    s: set[int]
    d: dict[int, int]
    p: Part
    opt: Part | None
    t: str

    def __init__(self) -> None:
        self.xs = [1, 2]
        self.s = {1}
        self.d = {1: 2}
        self.p = Part(1)
        self.opt = None
        self.t = "t"

    def swap(self) -> int:
        self.xs = [9]
        self.s = {8}
        self.p = Part(7)
        self.opt = Part(6)
        self.t = "u"
        return 5


def opt_n(p: Part | None, k: int) -> str:
    return "none" if p is None else str(p.n + k)


def part_n(p: Part, k: int) -> int:
    return p.n + k


class Views:
    def values(self) -> list[int]:
        return [1, 2]


class Box:
    def __call__(self, a: int, b: int) -> int:
        return a * 10 + b

    def make(self) -> Box:
        return self


def gen(n: int) -> Iterator[int]:
    yield n


def shows_signs() -> str:
    d = {(-1, True): 1, (-True, 0): 2}
    kv = (1, "a", 2.5)
    return f"{kv[-1]} {kv[+1]} {kv[0]} {d[(-1, True)] + say('a', 1)} {d[(-True, 0)] + say('b', 2)} {[1, 2][-1] + say('c', 1)} {[1, 2][~0] + say('d', 1)} {say('e', 1) + [1, 2][-True]}"


def shows_div(a: float, b: int) -> str:
    out: list[str] = []
    for z in [0, 1]:
        try:
            out.append(str((a / 0.0 if z == 0 else a / 2.0) + boom("x")))
        except (ZeroDivisionError, ValueError) as e:
            out.append(type(e).__name__)
        try:
            out.append(str((b % (0 - 0), boom("y"))))
        except (ZeroDivisionError, ValueError) as e:
            out.append(type(e).__name__)
        try:
            out.append(str((a / 0.0, boom("y"))))
        except (ZeroDivisionError, ValueError) as e:
            out.append(type(e).__name__)
        try:
            out.append(str((a / -0.0, b // 3, boom("y"))))
        except (ZeroDivisionError, ValueError) as e:
            out.append(type(e).__name__)
    return " ".join(out)


def shows_folds(xs: list[int], ss: list[str], ps: list[Part], h: Hold) -> str:
    a = sum([x for x in xs]) + h.swap()
    b = (max([s for s in ss]), h.swap(), min([x for x in xs]))
    c = (any([gen(x) for x in xs]), h.swap())
    d = (
        any([p.n > 1 for p in ps]),
        h.swap(),
        all([str(p.n) for p in ps]),
        sum([x for x in xs], 3),
        min([x for x in h.xs], default=h.swap()),
    )
    return f"{a} {b} {c} {d}"


def shows_fields() -> str:
    h = Hold()
    a = h.xs[0] + h.swap()
    h = Hold()
    b = (len(h.xs), h.swap(), len(h.xs))
    h = Hold()
    h.s.add(h.swap())
    c = sorted(h.s)
    h = Hold()
    c2 = (h.s.issubset({1, 2, h.swap()}), h.d.get(h.swap()), h.p.both([h.swap()], h.swap()))
    h = Hold()
    e = (opt_n(h.opt, h.swap()), part_n(h.p, h.swap()), h.t.join(["a", str(h.swap())]))
    h = Hold()
    f = h.d[1] + h.swap() + h.d[1]
    h = Hold()
    g = (h.p.n, h.swap(), h.p.n, h.p.one([h.swap()]))
    return f"{a} {b} {c} {c2} {e} {f} {g}"


def shows_receivers(xs: list[int]) -> str:
    p = Part(1)
    a = (p + p).both([say("i", x) for x in xs], say("last", 2))
    b = (p + p).one([say("j", x) for x in xs])
    c = Part(3).both(xs, say("k", 1))
    d = Part(say("first", 4)).both([x for x in xs], 5)
    e = Box().make()(say("m", 1), say("n", 2))
    f = Box()(say("o", 1), say("p", 2))
    fs = [Box(), Box()]
    g = fs[say("q", 0)](say("r", 1), say("s", 2))
    return f"{a} {b} {c} {d} {e} {f} {g}"


def shows_repeats(n: int, t: bool) -> str:
    return f"{[say('a', 1), say('b', 2)] * n} {[1] * t} {n * [3]} {([0] * n)[0] + say('z', 1)} {[[n]] * 2}"


def shows_views(v: Views, d: dict[str, int], h: Hold) -> str:
    return f"{([x for x in v.values()], h.swap(), [x for x in h.xs])} {(sorted([k for k in d.values()]), h.swap(), [k + str(x) for k, x in d.items() if x > 1], len({k: x for k, x in d.items()}), {x for x in d.values()})}"


def shows_kwargs(**kw: int) -> str:
    return ",".join(sorted(kw)) + str(sum(kw.values()))


def shows_compare(h: Hold, xs: list[int], p: Part) -> str:
    return f"{(h.xs == xs, h.swap(), h.xs == xs)} {(p is p, h.swap(), p is not h.p, h.p is p)} {(1 in xs, h.swap(), 'a' < 'b', 3 not in xs)} {(h.xs < xs, h.swap())} {(p == p, h.swap())}"


def pw(a: float, n: int, i: int) -> str:
    return f"{(a ** 2, say('w', 1), i ** 3, i ** n, a ** -1)}"


class Deep:
    h: Hold | None
    k: Hold

    def __init__(self) -> None:
        self.h = Hold()
        self.k = Hold()

    def drop(self) -> int:
        self.h = None
        self.k = Hold()
        return 1


class Deeper(Deep):
    q: list[int] = [4]


def shows_narrowed(d: Deep, o: object, e: Deep) -> str:
    out = ""
    if d.h is not None:
        out += f"{d.h.xs[0] + d.drop()} "
    e.h = Hold()
    if e.h is not None:
        out += f"{e.h.xs[say('x0', 1)]} {e.h.p.both([say('x1', 1)], say('x2', 2))} {part_n(e.h.p, say('x3', 1))} "
        out += f"{e.h.xs[0] + say("nh", 1)} {(e.h.p.n, say("nh2", 1))} "
    out += f"{d.k.xs[0] + d.drop()} "
    if isinstance(o, int):
        out += f"{(o, d.drop(), o + 1)} {o + d.drop()} "
    if isinstance(e, Deeper):
        out += f"{e.q[say('x4', 0)]} {e.k.xs[say('x5', 1)]} {e.k.p.both([say('x6', 1)], say('x7', 2))} "
        out += f"{e.q[0] + say("eq", 1)} {e.k.xs[0] + say("ek", 1)} "
        out += f"{e.q[say('x4', 0)]} {e.k.xs[say('x5', 1)]} {e.k.p.both([say('x6', 1)], say('x7', 2))} "
        out += f"{e.q[0] + e.drop()} {(e.k.p.n, e.drop())}"
    return out


def total(p: Part, xs: list[int]) -> int:
    return p.n + len(xs)


def shows_loops_in_arguments(p: Part, xs: list[int]) -> str:
    a = (p + p).both(sorted({x for x in xs}), 1)
    b = (p + p).both([1], len({x: 1 for x in xs}))
    c = (p + p).both([1], sorted(xs, key=lambda x: -x)[0])
    d = (p + p).both([2], sum([y for x in xs for y in [x, x]]) + 1)
    return f"{a} {b} {c} {d}"


def shows_many_clauses() -> str:
    xs = [
        a0
        for a0 in range(1)
        for a1 in range(1)
        for a2 in range(1)
        for a3 in range(1)
        for a4 in range(1)
        for a5 in range(1)
        for a6 in range(1)
        for a7 in range(1)
        for a8 in range(1)
        for a9 in range(1)
        for a10 in range(1)
        for a11 in range(1)
        for a12 in range(1)
        for a13 in range(1)
        for a14 in range(1)
        for a15 in range(1)
        for a16 in range(1)
        for a17 in range(1)
        for a18 in range(1)
        for a19 in range(1)
        for a20 in range(1)
        for a21 in range(1)
        for a22 in range(1)
        for a23 in range(1)
        for a24 in range(1)
        for a25 in range(1)
        for a26 in range(1)
        for a27 in range(1)
        for a28 in range(1)
        for a29 in range(1)
        for a30 in range(1)
        for a31 in range(1)
        for a32 in range(1)
    ]
    return f"{(xs, say('mc', 1))} {([a0 for a0 in range(1) for a1 in range(1) for a2 in range(1) for a3 in range(1) for a4 in range(1) for a5 in range(1) for a6 in range(1) for a7 in range(1) for a8 in range(1) for a9 in range(1) for a10 in range(1) for a11 in range(1) for a12 in range(1) for a13 in range(1) for a14 in range(1) for a15 in range(1) for a16 in range(1) for a17 in range(1) for a18 in range(1) for a19 in range(1) for a20 in range(1) for a21 in range(1) for a22 in range(1) for a23 in range(1) for a24 in range(1) for a25 in range(1) for a26 in range(1) for a27 in range(1) for a28 in range(1) for a29 in range(1) for a30 in range(1) for a31 in range(1) for a32 in range(1)], say('mc2', 1))}"


def shows_tuple_index() -> str:
    kv = (1, "a", 2.5)
    return f"{(kv[~0], say('ti', 1), kv[-True])}"


def test_order() -> None:
    assert show(shows_signs()) == ("2.5 a 1 2 4 3 3 3")
    assert show(shows_div(1.5, 7)) == (
        "ZeroDivisionError ZeroDivisionError ZeroDivisionError ZeroDivisionError ValueError ZeroDivisionError"
        " ZeroDivisionError ZeroDivisionError"
    )
    assert show(shows_folds([1, 2], ["a", "b"], [Part(1), Part(2)], Hold())) == (
        "8 ('b', 5, 1) (True, 5) (True, 5, True, 6, 9)"
    )
    assert show(shows_fields()) == ("6 (2, 5, 1) [8] (True, None, '7 [5] 5') ('none', 12, 'au5') 9 (1, 5, 7, '7 [5]')")
    assert show(shows_receivers([1, 2])) == ("2 [1, 2] 2 2 [1, 2] 3 [1, 2] 1 4 [1, 2] 5 12 12 12")
    assert show(shows_repeats(2, True)) == ("[1, 2, 1, 2] [1] [3, 3] 1 [[2], [2]]")
    assert show(shows_views(Views(), {"a": 1, "b": 2}, Hold())) == ("([1, 2], 5, [9]) ([1, 2], 5, ['b2'], 2, {1, 2})")
    assert show(shows_kwargs(a=say("ka", 1), b=say("kb", 2)), shows_kwargs(**{"x": say("kc", 1)})) == ("a,b3 x1")
    assert show(shows_compare(Hold(), [1, 2], Part(1))) == (
        "(True, 5, False) (True, 5, True, False) (True, 5, True, True) (False, 5) (True, 5)"
    )
    assert show(shows_narrowed(Deep(), 3, Deeper())) == (
        "2 2 1 [1] 2 2 2 (1, 1) 2 (3, 1, 4) 4 4 2 1 [1] 2 5 2 4 2 1 [1] 2 5 (1, 1)"
    )
    assert show(shows_loops_in_arguments(Part(1), [2, 1]), shows_many_clauses(), shows_tuple_index()) == (
        "2 [1, 2] 1 2 [1] 2 2 [1] 2 2 [2] 7 ([0], 1) ([0], 1) (2.5, 1, 2.5)"
    )
    assert show(pw(2.0, 2, 3), LOG) == (
        "(4.0, 1, 27, 9, 0.5) ['a', 'b', 'c', 'd', 'e', 'add', 'i', 'i', 'last', 'add', 'j', 'j', 'k', "
        "'first', 'm', 'n', 'o', 'p', 'q', 'r', 's', 'a', 'b', 'z', 'ka', 'kb', 'kc', 'x0', 'x1', 'x2', 'x3',"
        " 'nh', 'nh2', 'x4', 'x5', 'x6', 'x7', 'eq', 'ek', 'x4', 'x5', 'x6', 'x7', 'add', 'add', 'add', "
        "'add', 'mc', 'mc2', 'ti', 'w']"
    )


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_order, test_order.__name__)
