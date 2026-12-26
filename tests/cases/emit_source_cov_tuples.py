# natpy-test: kind=case expect=run
# summary: tuples converted slot by slot: nested ones into tuple[T, ...], object and float slots, handles into
#   nullable bases, spreads of tuples into displays of tuple[T, ...], tuple displays whose elements run code or
#   move, chained and parallel targets
# exercises: 02-runtime-library/tuple.md, 04-compiler-internals/conversion-ir.md
from __future__ import annotations

import copy
from collections.abc import Callable, Iterator, Sequence
from test_registry import ITestRegistry


class B:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class D(B):
    pass


def nested(x: tuple[tuple[int, int], tuple[int, int]]) -> list[str]:
    a: Sequence[object] = x
    b: tuple[tuple[int, ...], ...] = x
    c: tuple[tuple[float, float], tuple[float, float]] = x
    d: tuple[object, object] = x
    e: tuple[tuple[int, ...], tuple[int, int]] = x
    return [str(len(a)), str(b), str(c[0][0] + 0.5), str(d), str(e)]


def opts(x: tuple[int | None, int], y: tuple[D, D | None], z: tuple[D, int]) -> list[str]:
    a: tuple[float | None, float] = x
    b: tuple[B, B | None] = y
    c: tuple[B | None, B | None] = y
    e: tuple[object, object] = z
    f: tuple[float, float] | None = (1, 2)
    g: tuple[B | None, int] | None = z
    out = [str(b[0].n), str(c[0] is None), str(isinstance(e[0], D))]
    if f is not None and g is not None:
        out.append(f"{f[0]:.1f}{g[1]}")
    i, j = a
    out.append(str(i is None) + f"{j:.1f}")
    return out


def nones() -> list[str]:
    u = (None, 1)
    v: tuple[object | None, object] = u
    w: tuple[None, int] = (None, 2)
    return [str(v), str(w)]


def order(xs: list[int]) -> list[int]:
    a = [1]
    b = a
    t = (a, xs.append(3), b)
    return t[0] + xs


def unpack(ps: list[tuple[int, int]]) -> list[tuple[int, ...]]:
    xs: list[tuple[int, ...]] = [*ps, (1, 2, 3)]
    return xs


def star(t: tuple[int, int], s: Sequence[int]) -> tuple[object, ...]:
    return (*t, "a", *s)


def box(r: range | None, t: tuple[int, int] | None, c: Callable[[], int] | None) -> list[object | None]:
    return [r, t]


def swap(n: int) -> tuple[int, int]:
    a, b = 1, n
    a, a = b, 5
    w, w = 1, 7
    p, q = (x for x in [1, 2]), 3
    u, v = None, 4
    return a + sum(p) + q + v + w, b


def convs(x: tuple[int, int]) -> float:
    a: tuple[float, float]
    b: tuple[float, float]
    a = b = x
    c: float
    c = d = 2
    return a[0] + b[1] + c + d


def fnt(f: Callable[[int], int]) -> int:
    t = (f, 2)
    return t[0](t[1])


def test_tuples() -> None:
    assert str(nested(((1, 2), (3, 4)))) == "['2', '((1, 2), (3, 4))', '1.5', '((1, 2), (3, 4))', '((1, 2), (3, 4))']"
    assert str(opts((None, 2), (D(1), None), (D(2), 3))) == "['1', 'False', 'True', '1.03', 'True2.0']"
    assert str(nones()) == "['(None, 1)', '(None, 2)']"
    assert str(order([1, 2])) == '[1, 1, 2, 3]'
    assert str(unpack([(1, 2)])) == '[(1, 2), (1, 2, 3)]'
    assert str(star((1, 2), [3, 4])) == "(1, 2, 'a', 3, 4)"
    assert str(box(range(2), (1, 2), None)) == '[range(0, 2), (1, 2)]'
    assert str(box(None, None, None)) == '[None, None]'
    assert str(swap(2)) == '(22, 2)'
    assert convs((1, 2)) == 7
    assert fnt(lambda n: n + 1) == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tuples, test_tuples.__name__)
