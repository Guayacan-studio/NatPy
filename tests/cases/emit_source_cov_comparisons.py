# natpy-test: kind=case expect=run
# summary: comparisons that are not decided by the operands' static types: is with True, an enum member and an object
#   against a type parameter or an object, tuples whose slots compare by identity, mixed sequences in every
#   order, a bare self on the right, functions, None on the left, membership in literals and enum classes
# exercises: 03-semantics/operators-dunders.md, 01-type-system/runtime-type-info.md
from __future__ import annotations

from collections.abc import Callable, Sequence, Set
from enum import Enum, IntEnum, StrEnum
from test_registry import ITestRegistry


class Color(Enum):
    RED = 1
    BLUE = 2


class Lv(IntEnum):
    LO = 1
    HI = 2


class S(StrEnum):
    A = "a"
    B = "b"


class C:
    k: int

    def __init__(self, k: int) -> None:
        self.k = k

    def __eq__(self, o: object) -> bool:
        return isinstance(o, C) and o.k == self.k

    def __lt__(self, o: C) -> bool:
        return self.k < o.k

    def less(self, o: C) -> bool:
        return o < self


class N:
    k: int

    def __init__(self, k: int) -> None:
        self.k = k

    def __eq__(self, o: object | None) -> bool:
        return o is None or (isinstance(o, N) and o.k == self.k)

    def eq2(self, o: N) -> bool:
        return o == self


class Sub:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __rsub__(self, o: Plain) -> str:
        return f"{o.n}-{self.n}"


class Plain:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def minus(self, s: Sub) -> str:
        return self - s


def is_true[T](t: T) -> bool:
    return t is True


def is_obj[T](t: T, o: object) -> bool:
    return t is o


def tup_eq[T](a: tuple[T, int], b: tuple[T, int]) -> bool:
    return a == b


def tup_opt(a: tuple[object, int] | None, b: tuple[object, int] | None) -> bool:
    return a == b


def pick() -> type[Color]:
    return Color


def enum_kind[E: Color](e: E) -> bool:
    return e is Color.RED


def orders(xs: list[int], ys: Sequence[int], a: tuple[int, ...], b: tuple[int, int]) -> list[bool]:
    return [a >= b, a <= b, a > b, a < b, a == b, a != b]


def note(xs: list[int]) -> Color:
    xs.append(1)
    return Color.RED


def sets(s: Set[int], f: frozenset[int], xs: list[int]) -> list[bool]:
    o: object = xs
    return [isinstance(f, frozenset), isinstance(f, set)]


def tuples(t: tuple[int, int], v: tuple[int, ...], q: Sequence[int], k: Callable[[], int]) -> list[bool]:
    return [isinstance(t, tuple), isinstance(v, tuple), isinstance(q, tuple)]


def inc(n: int) -> int:
    return n + 1


def fns(f: Callable[[int], int], o: object) -> list[bool]:
    return [f == inc, f is inc]


def gen_truth() -> int:
    g = (x for x in [1])
    if g:
        return 1
    return 0


def nl(c: C | None, d: C) -> list[bool]:
    return [c == d, d == c, None == c, c == None, c != d]


def big(x: int, s: str) -> list[bool]:
    return [x in (1, 2, 3), s in ("a", "b"), x not in [1, 2], x in {5, 6}]


def test_comparisons() -> None:
    a, b = C(1), C(2)
    assert not a.less(b)
    assert b.less(a)
    assert None == N(3)
    assert Plain(1).minus(Sub(2)) == "1-2"
    x: object = Color.RED
    assert is_true(True)
    assert not is_true(1)
    assert is_obj(a, a)
    assert not is_obj(1, a)
    assert x is Color.RED
    assert not (x is Color.BLUE)
    assert str(pick().RED) == 'Color.RED'
    assert a.k == 1
    assert tup_eq((1, 2), (1, 2))
    assert not tup_eq(("a", 2), ("b", 2))
    assert not ((a, 1) != (C(1), 1))
    assert not tup_opt((1, 2), None)
    assert tup_opt((1, 2), (1, 2))
    assert tup_opt(None, None)
    assert str(orders([1], [1], (1, 2), (1, 3))) == '[False, True, False, True, False, True]'
    assert str(orders([1], [1], (1, 3), (1, 3))) == '[True, True, False, False, True, False]'
    ns: list[int] = []
    assert note(ns) in Color
    assert str(ns) == '[1]'
    assert Color.BLUE in Color
    assert enum_kind(Color.RED)
    assert str(sets({1}, frozenset({1}), [1])) == '[True, False]'
    assert str(tuples((1, 2), (1,), [1], lambda: 1)) == '[True, True, False]'
    assert str(tuples((1, 2), (1,), (1, 2), lambda: 1)) == '[True, True, True]'
    assert str(fns(inc, 3)) == '[True, True]'
    assert gen_truth() == 1
    assert str(nl(None, a)) == '[False, False, True, True, True]'
    assert str(nl(a, a)) == '[True, True, False, False, False]'
    assert str(big(1, "a")) == '[True, True, False, False]'
    assert str(big(5, "z")) == '[False, False, True, True]'
    assert Color.__class__ is type(Color)
    assert C.__module__ == C.__module__
    assert C.__name__ == "C"
    assert Color.__name__ == "Color"
    assert S.A.value == "a"
    assert Lv.HI.name == "HI"
    assert str([x.value for x in sorted(Lv)]) == '[1, 2]'
    assert str([x.value for x in sorted(S)]) == "['a', 'b']"
    assert str([x.value for x in sorted(Lv, reverse=True)]) == '[2, 1]'
    assert str([x.name for x in sorted(Color, key=lambda c: -c.value)]) == "['BLUE', 'RED']"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_comparisons, test_comparisons.__name__)
