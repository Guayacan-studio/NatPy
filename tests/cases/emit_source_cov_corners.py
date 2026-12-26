# natpy-test: kind=case expect=run
# summary: loops that rebind what they iterate, end in an `else` that rebinds the counter or walk a copy of a dict; stores
#   whose two sides raise; reflected operators, comparisons and in-place operators with a bare `self`; members of value
#   types in containers; `isinstance` against a class held in a variable
# exercises: 03-semantics/control-flow.md, 03-semantics/operators-dunders.md, 01-type-system/runtime-type-info.md
from __future__ import annotations

from collections.abc import Callable, Iterator
from enum import StrEnum
from functools import wraps
from typing import Final
from natpy import value_type
from test_registry import ITestRegistry


class C:
    n: int

    def __init__(self, n: int = 3) -> None:
        self.n = n


class D(C):
    pass


class S(StrEnum):
    X = "x"


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


KLASS: type[C] = D
T3: Final[tuple[int, int, int]] = (7, 8, 9)


def eff(log: list[int], n: int) -> int:
    log.append(n)
    return n


def in_else() -> int:
    s = 0
    for i in range(3):
        s += T3[i]
    else:
        i = 9
    return s + i


def class_values(o: object) -> list[object]:
    fs = frozenset("a")
    return [fs, KLASS.__name__, isinstance(o, KLASS), type(o) is KLASS, KLASS is D, Box.__name__]


def same_target() -> int:
    a, a = 1, 2
    x: int = a
    x: int
    return a + x


def rebound(xs: list[int], ys: list[int]) -> list[int]:
    out: list[int] = []
    for i, x in enumerate(xs):
        xs = [9]
        out.append(i + x)
    for a, b in zip(ys, ys):
        ys = []
        out.append(a + b)
    for r in reversed(xs):
        xs = [1, 2, 3]
        out.append(r)
    return out + xs + ys


def copies(d: dict[str, int]) -> list[str]:
    out: list[str] = []
    for k in d.copy():
        out.append(k)
    for k, *w in d.items():
        out.append(k + str(w))
    return out + [k for k in d.copy()]


class Two:
    def __iter__(self) -> Iterator[int]:
        yield 1
        yield 2


def generated_iter() -> int:
    x = 0
    for x in Two():
        pass
    return x


def defaults(log: list[int]) -> list[int]:
    xs = [1, 2]
    d = {"a": 1}
    out = [next((i for i in range(2) if i > 5), eff(log, 1)), next((x for i, x in enumerate(xs) if x > 5), eff(log, 2))]
    out += [next((x for x in range(eff(log, 3)) if x > 5), eff(log, 4)), next((v for v in d.values() if v > 5), eff(log, 5))]
    out.append(next((x for i, x in enumerate([eff(log, 6)]) if x > 9), eff(log, 7)))
    return out


class H:
    _p: Iterator[C]
    b: C

    def __init__(self) -> None:
        self._p = iter([C(1)])
        self.b = C(4)

    @property
    def p(self) -> Iterator[C]:
        return self._p

    @p.setter
    def p(self, v: Iterator[C]) -> None:
        self._p = v

    @property
    def q(self) -> C:
        return self.b


class Hold:
    h: H

    def __init__(self) -> None:
        self.h = H()

    @property
    def hp(self) -> H:
        return self.h


def derived() -> Iterator[D]:
    yield D(1)
    yield D(2)


def replace(h: H) -> int:
    h.b = C(10)
    return 1


def properties() -> list[int]:
    h = H()
    h.p = derived()
    o = Hold()
    o.hp.b.n += replace(o.h)
    o.hp.q.n += 1
    return [x.n for x in h.p] + [o.h.b.n]


def both_raise(xs: list[int], ys: list[int], i: int, j: int, d: dict[str, int]) -> str:
    try:
        xs[i] += ys[j]
        xs[i] += d["z"]
    except (IndexError, KeyError) as e:
        return type(e).__name__ + str(xs)
    return str(xs)


class Right:
    def __rtruediv__(self, o: object) -> str:
        return "r" + type(o).__name__

    def __rmatmul__(self, o: object) -> str:
        return "m" + type(o).__name__


class Left:
    def go(self, n: Right) -> list[str]:
        return [self / n, self @ n]


class LikeNone:
    def __eq__(self, o: object | None) -> bool:
        return o is None

    def __hash__(self) -> int:
        return 1


def against_none(x: LikeNone | None) -> list[bool]:
    return [None == x, x == None, None != x, x != None]


def two_types() -> list[bool]:
    a: tuple[int, int] = (1, 2)
    b: tuple[float, float] = (1.0, 2.5)
    s: str = "y"
    return [a >= b, a <= b, a < b, a > b, a == b, s is S.X]


def spread(xs: list[object]) -> list[str]:
    out: list[str] = []
    try:
        raise ValueError(*xs)
    except ValueError as e:
        out.append(str(e.args))
    return out + [str(KeyError("a", *xs).args)]


def pick(c: bool, p: C, q: C) -> int:
    a = p
    b = q
    return (a if c else b).n + (p if c else q).n


@value_type
class V:
    n: int
    xs: list[int]

    def __init__(self, n: int) -> None:
        self.n = n
        self.xs = [n]

    def __getitem__(self, i: int) -> int:
        return self.xs[i]

    def __setitem__(self, i: int, v: int) -> None:
        self.xs[i] = v

    def put(self, k: int) -> None:
        self.xs.append(k)
        self[0] = k

    def give(self, a: Acc) -> int:
        a += self
        return a.s


class Acc:
    s: int

    def __init__(self) -> None:
        self.s = 0

    def __iadd__(self, v: V) -> Acc:
        self.s += v.n
        return self


class Values:
    v: V
    vs: list[V]
    d: dict[str, V]

    def __init__(self) -> None:
        self.v = V(1)
        self.vs = [V(2)]
        self.d = {"a": V(3)}

    @property
    def pv(self) -> V:
        return self.v


def another(h: Values) -> int:
    h.v = V(50)
    return 1


def places() -> str:
    h = Values()
    old = h.v
    h.v.xs[0] += another(h)
    h.vs[0][0] = 8
    h.vs[0].put(4)
    h.d["a"].put(5)
    h.pv.put(6)
    t = (V(1), 2)
    t[0].put(9)
    m = V(3)
    m[0] += 2
    return str([old.xs, h.v.xs, h.vs[0].xs, h.d["a"].xs, t[0].xs, m.xs, [V(6).give(Acc())]])


def of_param[T: V](t: T) -> list[object]:
    return [isinstance(t, V), isinstance(t, int), isinstance(t, tuple), isinstance(t, (V, int)), t.n]


def nested(t: tuple[tuple[C, int], int], u: tuple[tuple[C | None, int], C | None], w: tuple[tuple[int, float], object]) -> str:
    return f"{t[1]} {u[1] is None} {w[0][1] + 1}"


def pair(log: list[int]) -> tuple[int, int]:
    log.append(2)
    return (1, 2)


def held(o: object, t: type) -> bool:
    return isinstance(o, t)


def by_variable(log: list[int]) -> str:
    out = ""
    ts: list[type] = [type((1, 2)), type(3), type(None), object, type("a"), type(range(3))]
    for t in ts:
        found = [isinstance((1, 2), t), isinstance(pair(log), t), isinstance(eff(log, 3), t), isinstance(range(eff(log, 1)), t)]
        found += [held((1, 2), t), held((), t), held(3, t), held(C(), t), held("s", t), isinstance(C(), t)]
        out += "".join(["x" if f else "." for f in found]) + " "
    return out


def later[**P, R](fn: Callable[P, R]) -> Callable[P, R]:

    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        r = fn(*args, **kwargs)
        s = fn(*args, **kwargs)
        return r if len(args) > 1 else s
    return wrapper


CALLS: list[int] = []


@later
def number(x: int) -> int:
    return x


@later
def nothing(x: int) -> None:
    CALLS.append(x)


def empties() -> list[int]:
    n = 0
    for x in []:
        n += 1
    for x2 in reversed([]):
        n += 1
    for i, x3 in enumerate([]):
        n += 1
    for a, b in zip([], []):
        n += 1
    for x4 in [] + []:
        n += 1
    for x7 in (y for y in []):
        n += 1
    for x8 in [[]]:
        for x9 in x8:
            n += 1
    out = [n] + [1 for x in []] + [1 for x in frozenset()] + [1 for x in [[]] for y in x]
    return out + [len([x for x in []]), sum(1 for x in []), next((3 for x in []), 4)]


def test_corners() -> None:
    assert in_else() == 33
    assert str(class_values(D())) == "[frozenset({'a'}), 'D', True, True, True, 'Box']"
    assert str(class_values(1)) == "[frozenset({'a'}), 'D', False, False, True, 'Box']"
    assert same_target() == 4
    assert rebound([1, 2], [3, 4]) == [1, 3, 6, 8, 9, 1, 2, 3]
    assert copies({"a": 1}) == ["a", "a[1]", "a"]
    assert generated_iter() == 2
    log: list[int] = []
    assert defaults(log) == [1, 2, 4, 5, 7]
    assert log == [1, 2, 3, 4, 5, 6, 7]
    assert properties() == [1, 2, 11]
    assert both_raise([1], [2], 0, 0, {"z": 1}) == "[4]"
    assert both_raise([1], [2], 3, 5, {}) == "IndexError[1]"
    assert both_raise([1], [2], 0, 5, {}) == "IndexError[1]"
    assert both_raise([1], [2], 0, 0, {}) == "KeyError[3]"
    assert Left().go(Right()) == ["rLeft", "mLeft"]
    assert against_none(None) == [True, True, False, False] and against_none(LikeNone()) == [True, True, False, False]
    assert two_types() == [False, True, True, False, False, False]
    assert spread([1, "b"]) == ["(1, 'b')", "('a', 1, 'b')"] and spread([]) == ["()", "('a',)"]
    assert pick(True, C(1), C(2)) == 2 and pick(False, C(1), C(2)) == 4
    assert places() == "[[2], [6, 6], [4, 4], [5, 5], [9, 9], [5], [6]]"
    assert str(of_param(V(4))) == "[True, False, False, True, 4]"
    assert nested(((D(), 1), 2), ((D(), 1), D()), ((1, 2.0), "a")) == "2 False 3.0"
    log.clear()
    assert by_variable(log) == "xx..xx.... ..x...x... .......... xxxxxxxxxx ........x. ...x...... "
    assert log == [2, 3, 1] * 6
    assert number(3) == 3
    nothing(4)
    assert CALLS == [4, 4]
    assert empties() == [0, 0, 0, 4]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_corners, test_corners.__name__)
