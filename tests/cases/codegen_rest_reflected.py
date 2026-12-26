# natpy-test: kind=case expect=run
# summary: a subclass's reflected operator is asked first through any inherited declaration: with a further defaulted
#   parameter, overloaded, declared by a generic or plain base, across generic hierarchies;
#   None on the left of a class whose reflected dunder takes None or its own class, beside a forward one
# exercises: 01-type-system/classes-inheritance.md §5e
from __future__ import annotations

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class A:
    def __add__(self, o: A) -> str:
        return "A+"

    def __sub__(self, o: object) -> str:
        return "A-"

    def __mul__(self, o: int) -> str:
        return "A*"


class B(A):
    def __radd__(self, o: A) -> str:
        return "rB"

    def __rsub__(self, o: A) -> str:
        return "rsB"


class C(B):
    def __radd__(self, o: A, z: int = 1) -> str:
        return "rC" + str(z)


class C2(B):
    def __radd__(self, o: object) -> str:
        return "rC2"


class C3(A):
    def __radd__(self, o: A | int) -> str:
        return "rC3"


class C5(C):
    def __radd__(self, o: A, z: int = 1) -> str:
        return "rC5"


class M1(A):
    pass


class M2(A):
    pass


class D(M1, M2):
    def __radd__(self, o: A) -> str:
        return "rD"


class Er(ValueError):
    def __add__(self, o: Er) -> str:
        return "E+"


class Er2(Er):
    def __radd__(self, o: Er) -> str:
        return "rE"


class G[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __add__(self, o: G[T]) -> str:
        return "G+" + str(self.v)


class H[T](G[T]):
    def __radd__(self, o: G[T]) -> str:
        return "rH" + str(self.v)


class I(G[int]):
    def __radd__(self, o: G[int]) -> str:
        return "rI" + str(self.v)


class Base:
    def __radd__(self, o: object) -> str:
        return "rBase"


class K2[T](Base):
    def __mul__(self, o: K2[T]) -> str:
        return "K2*"


class K3(K2[int]):
    def __rmul__(self, o: K2[int]) -> str:
        return "rK3"


class K4[T](K2[T]):
    def __rmul__(self, o: object) -> str:
        return "rK4"


class K5(K4[int]):
    def __add__(self, o: K5) -> str:
        return "K5+"


class K6(K5):
    def __radd__(self, o: object) -> str:
        return "rK6"


class P[T]:
    def __radd__(self, o: P[T]) -> str:
        return "rP"


class Q(P[int]):
    def __add__(self, o: Q) -> str:
        return "Q+"


class Q2(Q):
    def __radd__(self, o: P[int]) -> str:
        return "rQ2"


def f(a: A, b: A) -> str:
    return a + b + (a - b) + a * 3


def test_r3() -> None:
    xs: list[A] = [A(), B(), C(), C2(), C3(), C5(), D(), M1()]
    assert show([f(x, y) for x in xs for y in xs]) == (
        "['A+A-A*', 'rBrsBA*', 'rC1rsBA*', 'rC2rsBA*', 'rC3A-A*', 'rC5rsBA*', 'rDA-A*', 'A+A-A*', 'A+A-A*', "
        "'A+A-A*', 'rC1A-A*', 'rC2A-A*', 'A+A-A*', 'rC5A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', "
        "'A+A-A*', 'A+A-A*', 'A+A-A*', 'rC5A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*',"
        " 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*',"
        " 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*',"
        " 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*',"
        " 'A+A-A*', 'A+A-A*', 'A+A-A*', 'A+A-A*', 'rDA-A*', 'A+A-A*']"
    )
    assert show(Er() + Er2(), Er() + Er(), Er2() + Er()) == ("rE E+ E+")
    a: G[int] = G(1)
    b: G[int] = H(2)
    c: G[int] = I(3)
    assert show(a + b, a + c, b + c, c + b, a + a) == ("rH2 rI3 G+2 G+3 G+1")
    ks: list[K2[int]] = [K2(), K3(), K4[int](), K5(), K6()]
    assert show([x * y for x in ks for y in ks]) == (
        "['K2*', 'rK3', 'rK4', 'rK4', 'rK4', 'K2*', 'K2*', 'K2*', 'K2*', 'K2*', 'K2*', 'K2*', 'K2*', 'K2*', "
        "'K2*', 'K2*', 'K2*', 'K2*', 'K2*', 'K2*', 'K2*', 'K2*', 'K2*', 'K2*', 'K2*']"
    )
    k5: list[K5] = [K5(), K6()]
    assert show([x + y for x in k5 for y in k5]) == ("['K5+', 'rK6', 'K5+', 'K5+']")
    qs: list[Q] = [Q(), Q2()]
    assert show([x + y for x in qs for y in qs]) == ("['Q+', 'rQ2', 'Q+', 'Q+']")


class RootNn:
    pass


class RNn(RootNn):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __add__(self, o: int) -> int:
        return self.n + o

    def __radd__(self, o: RNn | None) -> int:
        return -1 if o is None else o.n

    def __sub__(self, o: RNn | None) -> int:
        return -5 if o is None else o.n

    def __rsub__(self, o: RootNn | None) -> int:
        return -2 if o is None else 2

    def __mul__(self, o: int) -> int:
        return o

    def __rmul__(self, o: object | None) -> str:
        return "None" if o is None else "obj"

    def __mod__(self, o: int) -> int:
        return o

    def __rmod__(self, o: RNn | None) -> int:
        return -3 if o is None else o.n

    def __truediv__(self, o: int) -> int:
        return o

    def __rtruediv__(self, o: RNn | None) -> int:
        return -4 if o is None else o.n

    def __and__(self, o: int) -> int:
        return o

    def __rand__(self, o: RNn | None) -> int:
        return -6

    def __lshift__(self, o: int) -> int:
        return o

    def __rlshift__(self, o: RNn | None) -> int:
        return -7


class SubNn(RNn):
    pass


class GNn[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __add__(self, o: int) -> int:
        return o

    def __radd__(self, o: GNn[T] | None) -> T:
        return self.v if o is None else o.v


class GSNn(GNn[int]):
    pass


def test_nn_added() -> None:
    r = RNn(1)
    assert show(None + r, None - r, None * r, None % r, None / r, None & r, None << r) == ("-1 -2 None -3 -4 -6 -7")
    assert show(r + 1, r - None, r - r, r * 2, r % 4, r / 5) == ("2 -5 1 2 4 5")
    assert show(None + SubNn(3), None - SubNn(3), SubNn(2) - SubNn(3)) == ("-1 -2 3")
    assert show(None + GNn("x"), GNn(1) + 3, None + GSNn(4)) == ("x 3 4")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_r3, test_r3.__name__)
    registry.add_test_method(test_nn_added, test_nn_added.__name__)
