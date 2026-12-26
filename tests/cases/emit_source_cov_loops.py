# natpy-test: kind=case expect=run
# summary: loop targets that are no plain name (an attribute, an element, a starred or nested one) over enumerate,
#   zip, reversed, dicts and enum classes; sequences bound inside a try, whose loops cannot hoist them; index
#   boxes with several guards; bounds that a call or the body rebinds
# exercises: 03-semantics/control-flow.md, 04-compiler-internals/refcount-elision.md
from __future__ import annotations

from array import array
from enum import Enum
from typing import Final
from test_registry import ITestRegistry
NAMES: tuple[str, str] = ("a", "b")
T: Final[tuple[int, int, int]] = (7, 8, 9)
LIM: int = 3


class Color(Enum):
    RED = 1
    BLUE = 2


class H:
    c: Color
    xs: list[int]
    w: int
    n: int

    def __init__(self) -> None:
        self.c = Color.RED
        self.xs = [4, 5, 6, 7, 8, 9]
        self.w = 2
        self.n = 0


def enums() -> list[str]:
    h = H()
    out: list[str] = []
    for h.c in Color:
        out.append(h.c.name)
    cs = [Color.RED]
    for cs[0] in Color:
        out.append(cs[0].name)
    return out


def indexed(xs: list[int], ys: list[int]) -> list[str]:
    out: list[str] = []
    for i, x in enumerate(xs):
        xs = [5, 6, 7]
        out.append(f"{i}{x}")
    for a, b in zip(ys, ys, strict=True):
        out.append(f"{a}{b}")
    q: float = 0.0
    for i, q in enumerate(ys):
        out.append(f"{q:.1f}")
    for q in reversed(ys):
        out.append(f"{q:.1f}")
    for i, *r in enumerate(ys):
        out.append(f"{i}{r}")
    z = [0, 0]
    for z[0], z[1] in enumerate(ys):
        out.append(str(z))
    for i, (z[0], c) in enumerate([(1, 2)]):
        out.append(f"{z}{c}")
    for [i, c] in enumerate(ys):
        out.append(f"{i}{c}")
    return out


def dicts(m: dict[str, int]) -> list[str]:
    out: list[str] = []
    ks = [""]
    for ks[0], v in m.items():
        out.append(f"{ks}{v}")
    for ks[0] in m:
        out.append(ks[0])
    for k, *r in m.items():
        out.append(f"{k}{r}")
    f: float = 0
    for k, f in m.items():
        out.append(f"{k}{f:.1f}")
    return out


def mk(n: int) -> list[int]:
    if n < 0:
        raise ValueError("x")
    return [1, 2, 3, n]


def deferred(n: int, m: int) -> int:
    try:
        xs = mk(n)
        d = b"abcdefgh"
        a = array("i", [1, 2, 3, 4, 5, 6])
        w = [1, 1, 1, 1, 1, 1]
        h = H()
    except ValueError:
        return -1
    ys = [1, 2, 3, 4, 5, 6, 7, 8]
    t = 0
    for i in range(n):
        t += xs[i] + d[i] + a[i]
        w[i] = i
    for i in range(n):
        for j in range(m):
            t += d[i * 2 + j] + a[i + j] + w[j] + ys[i * h.w + j]
    for i in range(n):
        for j in range(h.w):
            t += ys[i + j]
    for i in range(n):
        for j in range(h.n, 2):
            t += ys[i + j]
    for i in range(4):
        t += xs[i] + w[i]
    return t + sum(w)


def guarded(xs: list[int], ys: list[int], zs: bytes) -> int:
    t = 0
    for i in range(4):
        t += xs[i] + ys[i] + zs[i]
        for j in range(2):
            t += xs[i + j] + ys[i * 1 + j]
    return t


def nested(h: H, n: int) -> int:
    t = 0
    for i in range(n):
        for j in range(2):
            t += h.xs[i + j]
            for k in range(2):
                t += h.xs[i + j + k]
    return t
N: int = 3


def bump() -> None:
    global N
    N = 1


def globals_() -> int:
    global N
    N = 3
    k = 0
    for i in range(N):
        bump()
        k += 1
    for i in range(LIM):
        k += i
    return k


def shadow(ts: list[tuple[int, int]]) -> list[int]:
    return [T[0] for T in ts] + [T[i] for i in range(3)] + [T[i - 1] for i in range(2)]


def rebinds(xs: list[str]) -> str:
    out = ""
    for s in xs:
        s = s + "!"
        out += s
    return out


def els(n: int) -> str:
    i = 0
    for i in range(n):
        pass
    else:
        i = 9
    return str(i) + NAMES[n % 2]


def boxes(ys: list[int], h: H, n: int) -> int:
    try:
        k = H()
    except ValueError:
        return 0
    t = 0
    for i in range(n):
        for j in range(2):
            t += ys[i * k.w + j] + ys[i + j]
    return t


def nums(n: int, b: bool) -> int:
    t = 0
    for i in range(b):
        t += 1
    for i in range(+3, n, +2):
        t += i
    for n in range(True, 3, True):
        t += n
    return t


def flags(xs: list[tuple[bool, int]]) -> int:
    t = 0
    for p in xs:
        if p[0]:
            t += p[1]
    return t


def test_loops() -> None:
    assert str(enums()) == "['RED', 'BLUE', 'RED', 'BLUE']"
    assert str(indexed([1, 2, 3], [4, 5])) == "['01', '12', '23', '44', '55', '4.0', '5.0', '5.0', '4.0', '0[4]', '1[5]', '[0, 4]', '[1, 5]', '[1, 5]2', '04', '15']"
    assert str(dicts({"a": 1})) == '["[\'a\']1", \'a\', \'a[1]\', \'a1.0\']'
    assert deferred(2, 2) == 647
    assert deferred(-1, 2) == -1
    assert guarded([1, 2, 3, 4, 5], [1, 2, 3, 4, 5], b"abcd") == 462
    assert nested(H(), 2) == 64
    assert globals_() == 6
    assert str(shadow([(1, 2)])) == '[1, 7, 8, 9, 9, 7]'
    assert rebinds(["a", "b"]) == "a!b!"
    assert els(3) == "9b"
    assert boxes([1, 2, 3, 4, 5], H(), 2) == 18
    assert nums(7, True) == 12
    assert flags([(True, 2)]) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_loops, test_loops.__name__)
