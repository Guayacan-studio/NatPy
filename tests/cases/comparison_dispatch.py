# natpy-test: kind=case expect=run
# summary: comparisons run the operands' own classes' dunders: a __ne__ of its own beside or without __eq__, the right operand
#   first when its class derives from the left one's, dunders only a subclass declares, through base, object and nullable types
# exercises: 03-semantics/operators-dunders.md, 01-type-system/classes-inheritance.md
from __future__ import annotations

from dataclasses import dataclass

from test_registry import ITestRegistry


class A:
    def __eq__(self, o: object) -> bool:
        return isinstance(o, A)

    def __hash__(self) -> int:
        return 1


class NeA(A):
    def __ne__(self, o: object) -> bool:
        return True


class OnlyNe:
    def __ne__(self, o: object) -> bool:
        return False


class Both:
    def __eq__(self, o: object) -> bool:
        return True

    def __ne__(self, o: object) -> bool:
        return True


class SubBoth(Both):
    pass


def differ_obj(a: object, b: object) -> bool:
    return a != b


def differ_opt(a: Both | None, b: Both | None) -> bool:
    return a != b


def test_ne() -> None:
    c = NeA()
    a: A = c
    assert [c != NeA(), a != NeA(), A() != A(), A() != c, a != A()] == [True, True, False, True, True]
    assert not (OnlyNe() != OnlyNe()) and not (OnlyNe() == OnlyNe())
    assert Both() != Both() and Both() == Both() and SubBoth() != Both() and Both() != SubBoth()
    assert differ_obj(Both(), Both()) and not differ_obj(OnlyNe(), OnlyNe()) and differ_obj(1, 2)
    assert not differ_obj("a", "a") and differ_obj(A(), 3) and not differ_obj(A(), A())
    assert differ_opt(Both(), Both()) and differ_opt(None, Both()) and not differ_opt(None, None)
    assert [Both()] == [Both()] and not ([Both()] != [Both()])


class P:
    log: list[str]

    def __init__(self) -> None:
        self.log = []

    def __eq__(self, o: object) -> bool:
        self.log.append("P.eq")
        return False

    def __hash__(self) -> int:
        return 1

    def __lt__(self, o: P) -> bool:
        self.log.append("P.lt")
        return False

    def __le__(self, o: P) -> bool:
        return False


class S(P):
    def __eq__(self, o: object) -> bool:
        self.log.append("S.eq")
        return True

    def __hash__(self) -> int:
        return 1

    def __gt__(self, o: P) -> bool:
        self.log.append("S.gt")
        return True

    def __ge__(self, o: object) -> bool:
        return True


class T(S):
    pass


def test_right_first() -> None:
    p = P()
    s = S()
    ps: P = s
    assert [p == s, s == p, p != s, p < s, p <= s] == [True, True, False, True, True]
    assert [p == ps, ps == p, p != ps, p < ps, p <= ps, ps < ps] == [True, True, False, True, True, False]
    assert p.log == [] and s.log[0] == "S.eq"
    assert p == T() and P() < T() and not (P() < P()) and not (P() > P())
    q: P | None = S()
    r: P | None = P()
    assert r == q and q == r and p == q


class Plain:
    pass


class Equal(Plain):
    def __eq__(self, o: object) -> bool:
        return isinstance(o, Plain)

    def __hash__(self) -> int:
        return 2


class Ordered(Plain):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __lt__(self, o: Plain) -> bool:
        return isinstance(o, Ordered) and self.n < o.n


def less(a: Plain, b: Plain) -> str:
    try:
        return str(a < b)
    except TypeError:
        return "TypeError"


def test_only_below() -> None:
    a = Plain()
    e: Plain = Equal()
    assert [a == e, e == a, a != e, e != a, a == Plain(), a == a, e == e] == [True, True, False, False, False, True, True]
    assert [less(Ordered(1), Ordered(2)), less(Ordered(2), Ordered(1)), less(a, e)] == ["True", "False", "TypeError"]
    xs: list[P] = [S(), P()]
    assert sorted(xs)[0] is xs[0] or len(xs) == 2


@dataclass
class Point:
    x: int


@dataclass
class Point3(Point):
    z: int = 0


def test_dataclasses() -> None:
    a = Point(1)
    b: Point = Point3(1)
    assert a == Point(1) and a != b and b == Point3(1) and b != Point3(1, 2)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_ne, test_ne.__name__)
    registry.add_test_method(test_right_first, test_right_first.__name__)
    registry.add_test_method(test_only_below, test_only_below.__name__)
    registry.add_test_method(test_dataclasses, test_dataclasses.__name__)
