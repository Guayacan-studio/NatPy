# natpy-test: kind=case expect=run
# summary: operators and comparisons whose operand may be None, given an instance of a subclass, a nullable value, a
#   number, a str or None: on plain and generic classes and value types, in containers, sorted, as objects; a
#   comparison that raises
# exercises: 03-semantics/operators-dunders.md §3, §8
from __future__ import annotations

from collections.abc import Callable

from natpy import value_type
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class A:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __sub__(self, o: A | None) -> str:
        return "A-" + ("None" if o is None else str(o.n))

    def __mul__(self, o: object | None) -> str:
        return "A*" + str(o)

    def __rmul__(self, o: str | None) -> str:
        return "rA" + str(o)


class B(A):
    pass


class G[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __add__(self, o: G[T] | None) -> str:
        return "G" + str(self.v) + ("" if o is None else str(o.v))

    def __radd__(self, o: A | None) -> str:
        return "rG" + str(self.v) + ("" if o is None else str(o.n))


class H[T](G[T]):
    pass


def opt(b: bool) -> A | None:
    return B(9) if b else None


def test_t6() -> None:
    a = A(1)
    b = B(2)
    o = opt(True)
    assert show(a - b, a - a, b - b, b - a, a - o, a - opt(False), a * 3, a * "s", a * None) == (
        "A-2 A-1 A-2 A-1 A-9 A-None A*3 A*s A*None"
    )
    assert show(G(1) + H(2), G(1) + G(3), H(4) + G(5), b + G(1), a + H("q"), "x" * a) == ("G12 G13 G45 rG12 rGq1 rAx")
    g: G[int] | None = G(7)
    assert show(G(1) + g) == ("G17")


SEEN: list[str] = []


def seen() -> str:
    t = "".join(SEEN)
    SEEN.clear()
    return t


class AnyOp:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __eq__(self, o: object | None) -> bool:
        SEEN.append("e")
        if o is None:
            return True
        if not isinstance(o, AnyOp):
            return False
        return self.n % 10 == o.n % 10

    def __ne__(self, o: object | None) -> bool:
        SEEN.append("n")
        if o is None:
            return True
        if not isinstance(o, AnyOp):
            return False
        return self.n % 10 != o.n % 10

    def __lt__(self, o: object | None) -> bool:
        SEEN.append("l")
        if o is None:
            return True
        if not isinstance(o, AnyOp):
            return False
        return self.n % 10 < o.n % 10

    def __le__(self, o: object | None) -> bool:
        SEEN.append("L")
        if o is None:
            return True
        if not isinstance(o, AnyOp):
            return False
        return self.n % 10 <= o.n % 10

    def __gt__(self, o: object | None) -> bool:
        SEEN.append("g")
        if o is None:
            return True
        if not isinstance(o, AnyOp):
            return False
        return self.n % 10 > o.n % 10

    def __ge__(self, o: object | None) -> bool:
        SEEN.append("G")
        if o is None:
            return True
        if not isinstance(o, AnyOp):
            return False
        return self.n % 10 >= o.n % 10


class SubAny(AnyOp):
    pass


class OwnOp:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __eq__(self, o: OwnOp | None) -> bool:
        SEEN.append("e")
        if o is None:
            return True
        return self.n % 10 == o.n % 10

    def __ne__(self, o: OwnOp | None) -> bool:
        SEEN.append("n")
        if o is None:
            return True
        return self.n % 10 != o.n % 10

    def __lt__(self, o: OwnOp | None) -> bool:
        SEEN.append("l")
        if o is None:
            return True
        return self.n % 10 < o.n % 10

    def __le__(self, o: OwnOp | None) -> bool:
        SEEN.append("L")
        if o is None:
            return True
        return self.n % 10 <= o.n % 10

    def __gt__(self, o: OwnOp | None) -> bool:
        SEEN.append("g")
        if o is None:
            return True
        return self.n % 10 > o.n % 10

    def __ge__(self, o: OwnOp | None) -> bool:
        SEEN.append("G")
        if o is None:
            return True
        return self.n % 10 >= o.n % 10


class SubOwn(OwnOp):
    pass


class OnlyEq:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __eq__(self, o: object | None) -> bool:
        SEEN.append("e")
        if o is None:
            return True
        if not isinstance(o, OnlyEq):
            return False
        return self.n % 10 == o.n % 10


@value_type
class ValAny:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __eq__(self, o: object | None) -> bool:
        SEEN.append("e")
        if o is None:
            return True
        if not isinstance(o, ValAny):
            return False
        return self.n % 10 == o.n % 10

    def __lt__(self, o: object | None) -> bool:
        SEEN.append("l")
        if o is None:
            return True
        if not isinstance(o, ValAny):
            return False
        return self.n % 10 < o.n % 10

    def __le__(self, o: object | None) -> bool:
        SEEN.append("L")
        if o is None:
            return True
        if not isinstance(o, ValAny):
            return False
        return self.n % 10 <= o.n % 10

    def __gt__(self, o: object | None) -> bool:
        SEEN.append("g")
        if o is None:
            return True
        if not isinstance(o, ValAny):
            return False
        return self.n % 10 > o.n % 10

    def __ge__(self, o: object | None) -> bool:
        SEEN.append("G")
        if o is None:
            return True
        if not isinstance(o, ValAny):
            return False
        return self.n % 10 >= o.n % 10


@value_type
class ValOwn:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __eq__(self, o: ValOwn | None) -> bool:
        SEEN.append("e")
        if o is None:
            return True
        return self.n % 10 == o.n % 10

    def __lt__(self, o: ValOwn | None) -> bool:
        SEEN.append("l")
        if o is None:
            return True
        return self.n % 10 < o.n % 10

    def __le__(self, o: ValOwn | None) -> bool:
        SEEN.append("L")
        if o is None:
            return True
        return self.n % 10 <= o.n % 10

    def __gt__(self, o: ValOwn | None) -> bool:
        SEEN.append("g")
        if o is None:
            return True
        return self.n % 10 > o.n % 10

    def __ge__(self, o: ValOwn | None) -> bool:
        SEEN.append("G")
        if o is None:
            return True
        return self.n % 10 >= o.n % 10


@value_type
class Cm:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@value_type
class Meter:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __lt__(self, o: Cm | None) -> bool:
        return o is not None and self.n * 100 < o.n


def shorter(m: Meter, c: Cm, d: Cm | None) -> str:
    return f"{m < c} {m < d}"


class Plain:
    pass


class Late(Plain):
    def __eq__(self, o: object | None) -> bool:
        SEEN.append("late")
        return True


class Raises:
    def __eq__(self, o: object | None) -> bool:
        raise ValueError("eq")


class SubRaises(Raises):
    pass


def any_ops(a: AnyOp, b: AnyOp) -> str:
    return f"{a == b} {a != b} {a < b} {a <= b} {a > b} {a >= b} {seen()}"


def own_ops(a: OwnOp, b: OwnOp) -> str:
    return f"{a == b} {a != b} {a < b} {a <= b} {a > b} {a >= b} {seen()}"


def val_any(a: ValAny, b: ValAny) -> str:
    return f"{a == b} {a != b} {a < b} {a <= b} {a > b} {a >= b} {seen()}"


def val_own(a: ValOwn, b: ValOwn) -> str:
    return f"{a == b} {a != b} {a < b} {a <= b} {a > b} {a >= b} {seen()}"


def any_opt(a: AnyOp, b: AnyOp | None) -> str:
    return f"{a == b} {a != b} {b == a} {b != a} {b == None} {b != None} {None == b} {a == None} {None != a} {seen()}"


def own_opt(a: OwnOp, b: OwnOp | None) -> str:
    return f"{a == b} {a != b} {b == a} {b != a} {b == None} {b != None} {None == b} {a == None} {None != a} {seen()}"


def eq_opt(a: OnlyEq, b: OnlyEq | None) -> str:
    return f"{a == b} {a != b} {b == a} {b != a} {b == None} {b != None} {None == b} {a == None} {None != a} {seen()}"


def vany_opt(a: ValAny, b: ValAny | None) -> str:
    return f"{a == b} {a != b} {b == a} {b != a} {b == None} {b != None} {None == b} {a == None} {None != a} {seen()}"


def vown_opt(a: ValOwn, b: ValOwn | None) -> str:
    return f"{a == b} {a != b} {b == a} {b != a} {b == None} {b != None} {None == b} {a == None} {None != a} {seen()}"


def any_search(a: AnyOp, b: AnyOp, c: AnyOp) -> str:
    xs = [a, c]
    return f"{b in xs} {xs.count(b)} {xs.index(b)} {[a] == [b]} {(a, 1) == (b, 1)} {sorted([c, a])[0].n} {min(c, a).n} {seen()}"


def own_search(a: OwnOp, b: OwnOp, c: OwnOp) -> str:
    xs = [a, c]
    return f"{b in xs} {xs.count(b)} {xs.index(b)} {[a] == [b]} {(a, 1) == (b, 1)} {sorted([c, a])[0].n} {min(c, a).n} {seen()}"


def vany_search(a: ValAny, b: ValAny, c: ValAny) -> str:
    xs = [a, c]
    return f"{b in xs} {xs.count(b)} {xs.index(b)} {[a] == [b]} {(a, 1) == (b, 1)} {sorted([c, a])[0].n} {min(c, a).n} {seen()}"


def vown_search(a: ValOwn, b: ValOwn, c: ValOwn) -> str:
    xs = [a, c]
    return f"{b in xs} {xs.count(b)} {xs.index(b)} {[a] == [b]} {(a, 1) == (b, 1)} {sorted([c, a])[0].n} {min(c, a).n} {seen()}"


def dynamic(x: object, y: object) -> str:
    return f"{x == y} {x != y} {seen()}"


def at_object(a: AnyOp, o: object) -> str:
    return f"{a == o} {a < o} {a <= o} {a > o} {a >= o} {seen()}"


def nones(xs: list[AnyOp | None], a: AnyOp) -> str:
    return f"{a in xs} {xs.count(a)} {seen()}"


def late(p: Plain, q: Plain | None) -> str:
    return f"{p == q} {q == p} {seen()}"


def same(a: Raises, b: Raises | None) -> bool:
    return a == b


def tried(f: Callable[[], bool]) -> str:
    try:
        return str(f())
    except ValueError as e:
        return str(e)


def test_comparisons() -> None:
    a = AnyOp(1)
    assert show(
        any_ops(a, AnyOp(11)),
        any_ops(a, AnyOp(2)),
        any_ops(SubAny(1), SubAny(11)),
        any_opt(a, AnyOp(11)),
        any_opt(SubAny(1), None),
    ) == (
        "True False False True False True enlLgG False True True True False False enlLgG True False False "
        "True False True enlLgG True False True False True True True True True eneneneen True True True True "
        "True False True True True enenen"
    )
    assert show(
        own_ops(OwnOp(1), OwnOp(11)),
        own_ops(SubOwn(1), SubOwn(2)),
        own_opt(OwnOp(1), SubOwn(11)),
        own_opt(SubOwn(1), None),
    ) == (
        "True False False True False True enlLgG False True True True False False enlLgG True False True "
        "False True True True True True eneneneen True True True True True False True True True enenen"
    )
    assert show(eq_opt(OnlyEq(1), OnlyEq(11)), eq_opt(OnlyEq(1), None)) == (
        "True False True False True False True True False eeeeeeeee True False True False True False True "
        "True False eeeeee"
    )
    assert show(
        val_any(ValAny(1), ValAny(11)),
        val_any(ValAny(1), ValAny(2)),
        vany_opt(ValAny(1), ValAny(11)),
        vany_opt(ValAny(1), None),
    ) == (
        "True False False True False True eelLgG False True True True False False eelLgG True False True "
        "False True False True True False eeeeeeeee True False True False True False True True False eeeeee"
    )
    assert show(
        val_own(ValOwn(1), ValOwn(11)),
        val_own(ValOwn(1), ValOwn(2)),
        vown_opt(ValOwn(1), ValOwn(11)),
        vown_opt(ValOwn(1), None),
    ) == (
        "True False False True False True eelLgG False True True True False False eelLgG True False True "
        "False True False True True False eeeeeeeee True False True False True False True True False eeeeee"
    )
    assert show(
        any_search(a, AnyOp(11), AnyOp(2)),
        own_search(OwnOp(1), OwnOp(11), OwnOp(2)),
        vany_search(ValAny(1), ValAny(11), ValAny(2)),
        vown_search(ValOwn(1), ValOwn(11), ValOwn(2)),
    ) == (
        "True 1 0 True True 1 1 eeeeeell True 1 0 True True 1 1 eeeeeell True 1 0 True True 1 1 eeeeeell True"
        " 1 0 True True 1 1 eeeeeell"
    )
    assert show(
        dynamic(a, AnyOp(11)),
        dynamic(SubOwn(1), SubOwn(11)),
        dynamic(ValAny(1), ValAny(11)),
        dynamic(ValOwn(1), ValOwn(11)),
        dynamic(a, 3),
    ) == ("True False en True False en True False ee True False ee False False en")
    assert show(at_object(a, AnyOp(11)), at_object(a, 3), at_object(SubAny(5), SubAny(1))) == (
        "True False True False True elLgG False False False False False elLgG False False False True True " "elLgG"
    )
    assert show(nones([None, AnyOp(2)], a), late(Late(), None), late(Plain(), None), late(Late(), Late())) == (
        "True 1 eee True True latelate False False  True True latelate"
    )
    assert show(shorter(Meter(1), Cm(101), None), shorter(Meter(1), Cm(100), Cm(300))) == ("True False False True")
    assert show(
        tried(lambda: same(Raises(), None)),
        tried(lambda: same(SubRaises(), SubRaises())),
        tried(lambda: Raises() != None),
    ) == ("eq eq eq")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_t6, test_t6.__name__)
    registry.add_test_method(test_comparisons, test_comparisons.__name__)
