# natpy-test: kind=case expect=run
# summary: a fixed tuple or @value_type argument reaching a user dunder through an operator -- a binary
#   operator (forward and reflected), an augmented assignment (in-place dunder and its binary fallback), a
#   comparison, `in`, a subscript read, store or delete, a property setter, a call through `__call__` -- is
#   bound to the dunder's `const T&` parameter like an ordinary call's argument: a module variable, a field
#   or a container element the dunder could change while it runs is passed as a copy, so the dunder still
#   reads the value it was called with, as in CPython; a local or a temporary is bound as is.
# exercises: 01-type-system/value-vs-reference.md §4a, 03-semantics/operators-dunders.md,
#   03-semantics/dunder-methods.md

from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


@dataclass(frozen=True)
@value_type
class Vec:
    x: float
    y: float


G: Vec = Vec(1.0, 2.0)
SPAN: tuple[int, int] = (3, 4)


class Acc:
    total: float
    held: Vec
    pts: list[Vec]
    q: Vec

    def __init__(self) -> None:
        self.total = 0.0
        self.held = Vec(5.0, 6.0)
        self.pts = [Vec(7.0, 8.0)]
        self.q = Vec(9.0, 10.0)

    # Each dunder first replaces every place its argument could live, then reads the argument.
    def _clobber(self) -> None:
        global G, SPAN
        G = Vec(0.0, 0.0)
        SPAN = (0, 0)
        self.held = Vec(0.0, 0.0)
        self.q = Vec(0.0, 0.0)
        self.pts[0] = Vec(0.0, 0.0)

    def __add__(self, other: Vec) -> float:
        self._clobber()
        return other.x + other.y

    def __radd__(self, other: tuple[int, int]) -> float:
        self._clobber()
        return float(other[0] + other[1])

    def __iadd__(self, other: Vec) -> Acc:
        self._clobber()
        self.total += other.x
        return self

    def __sub__(self, other: Vec) -> Acc:
        self._clobber()
        r = Acc()
        r.total = self.total - other.y
        return r

    def __lt__(self, other: Vec) -> bool:
        self._clobber()
        return other.x > 0.5

    def __eq__(self, other: object) -> bool:
        return self is other

    def __contains__(self, item: Vec) -> bool:
        self._clobber()
        return item.x > 0.5

    def __getitem__(self, key: tuple[int, int]) -> int:
        self._clobber()
        return key[0] * 10 + key[1]

    def __setitem__(self, key: tuple[int, int], value: Vec) -> None:
        self._clobber()
        self.total = float(key[0]) + value.x

    def __delitem__(self, key: Vec) -> None:
        self._clobber()
        self.total = key.y

    def __call__(self, v: Vec) -> float:
        self._clobber()
        return v.x

    @property
    def p(self) -> Vec:
        return self.q

    @p.setter
    def p(self, v: Vec) -> None:
        self._clobber()
        self.total = v.x + v.y


def reset(a: Acc) -> None:
    global G, SPAN
    G = Vec(1.0, 2.0)
    SPAN = (3, 4)
    a.held = Vec(5.0, 6.0)
    a.q = Vec(9.0, 10.0)
    a.pts[0] = Vec(7.0, 8.0)


def test_binary_and_augmented() -> None:
    a = Acc()
    reset(a)
    assert a + G == 3.0
    reset(a)
    assert a + a.held == 11.0
    reset(a)
    assert a + a.pts[0] == 15.0
    reset(a)
    assert SPAN + a == 7.0
    reset(a)
    a += G
    assert a.total == 1.0
    reset(a)
    a += a.held
    assert a.total == 6.0
    reset(a)
    b = a - a.q
    assert b.total == 6.0 - 10.0
    reset(a)
    local = Vec(2.0, 3.0)
    assert a + local == 5.0
    assert a + Vec(1.0, 1.0) == 2.0


def test_compare_contains_and_subscripts() -> None:
    a = Acc()
    reset(a)
    assert a < G
    reset(a)
    assert a < a.held
    reset(a)
    assert G in a
    reset(a)
    assert a.pts[0] in a
    reset(a)
    assert a[SPAN] == 34
    reset(a)
    a[SPAN] = a.held
    assert a.total == 8.0
    reset(a)
    a[(1, 1)] = G
    assert a.total == 2.0
    reset(a)
    del a[a.q]
    assert a.total == 10.0


def test_setter_and_call() -> None:
    a = Acc()
    reset(a)
    a.p = a.q
    assert a.total == 19.0
    reset(a)
    a.p = G
    assert a.total == 3.0
    reset(a)
    assert a(a.held) == 5.0
    reset(a)
    assert a(G) == 1.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_binary_and_augmented, test_binary_and_augmented.__name__)
    registry.add_test_method(test_compare_contains_and_subscripts, test_compare_contains_and_subscripts.__name__)
    registry.add_test_method(test_setter_and_call, test_setter_and_call.__name__)
