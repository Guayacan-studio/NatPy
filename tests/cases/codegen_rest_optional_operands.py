# natpy-test: kind=case expect=run
# summary: operators whose operand may be None, given an instance of a subclass, a nullable value, a number, a str or None,
#   on plain and generic classes
# exercises: 03-semantics/operators-dunders.md §3
from __future__ import annotations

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


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_t6, test_t6.__name__)
