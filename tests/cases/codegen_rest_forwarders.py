# natpy-test: kind=case expect=run
# summary: what a wider override gives each parameter its base has not: defaults, hoisted defaults, collected *args,
#   keyword-only arguments; and results that are ranges
# exercises: 01-type-system/classes-inheritance.md §5d
from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from typing import Protocol

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


SEEN: list[int] = []


class An:
    pass


class Ca(An):
    pass


class A:
    def seq(self) -> Sequence[int]:
        return [1]

    def it(self) -> Iterable[int]:
        return [1]

    def a(self, x: int) -> object:
        return 1

    def b(self, x: int, *, k: int = 1, q: str = "q") -> str:
        return "A"

    def c(self, x: int, *r: int) -> str:
        return "A"

    def d(self, x: int, *r: Ca) -> str:
        return "A"

    def e(self, x: int, **kw: int) -> str:
        return "A"

    def f(self, x: int, y: int) -> str:
        return "A"

    def g(self) -> None:
        pass

    def h(self, xs: tuple[int, ...] = ()) -> str:
        return "Ah" + str(xs)

    def i(self, x: Ca, y: Ca) -> str:
        return "A"

    def j(self, *, k: int, l: Ca | None = None) -> str:
        return "A"


class B(A):
    def seq(self) -> range:
        return range(3)

    def it(self) -> range:
        return range(4)

    def a(self, x: int, y: list[int] = [1, 2], z: dict[str, int] | None = None) -> int:
        y.append(1)
        return len(y)

    def b(self, x: int, k: int = 5, q: str = "z", w: float = 1.5) -> str:
        return f"B{x}{k}{q}{w}"

    def c(self, *r: int) -> str:
        return "B" + str(list(r))

    def d(self, x: int, *r: An, k: int = 4) -> str:
        return "B" + str(len(r)) + str(k)

    def e(self, x: int, *z: int, **kw: int) -> str:
        return "B" + str(len(kw)) + str(len(z))

    def f(self, x: int, *r: int) -> str:
        return "B" + str(list(r))

    def g(self, x: int = 2) -> None:
        SEEN.append(x)

    def h(self, xs: tuple[int, ...] = (), y: int = 2) -> str:
        return "Bh" + str(xs) + str(y)

    def i(self, *xs: An) -> str:
        return "B" + str(len(xs))

    def j(self, *, k: int, l: An | None = None, m: list[int] = [], **kw: int) -> str:
        return "B" + str(k) + str(l is None) + str(len(m))


class C(B):
    def it(self) -> range:
        return range(5)

    def h(self, xs: tuple[int, ...] = (), y: int = 2, *z: str) -> str:
        return "Ch" + str(xs) + str(y)


def go(x: A) -> str:
    x.g()
    return f"{list(x.seq())} {list(x.it())} {x.a(1)} {x.a(1)} {x.b(1)} {x.b(1, k=3)} {x.c(1, 2, 3)} {x.d(1, Ca())} {x.e(1, z=3)} {x.f(1, 2)} {x.h()} {x.h((3,))} {x.i(Ca(), Ca())} {x.j(k=1)} {x.j(k=1, l=Ca())}"


def test_s7() -> None:
    assert show([go(x) for x in [A(), B(), C()]], SEEN) == (
        "['[1] [1] 1 1 A A A A A A Ah() Ah(3,) A A A', '[0, 1, 2] [0, 1, 2, 3] 3 4 B15z1.5 B13z1.5 B[1, 2, 3]"
        " B14 B10 B[2] Bh()2 Bh(3,)2 B2 B1True0 B1False0', '[0, 1, 2] [0, 1, 2, 3, 4] 5 6 B15z1.5 B13z1.5 "
        "B[1, 2, 3] B14 B10 B[2] Ch()2 Ch(3,)2 B2 B1True0 B1False0'] [2, 2]"
    )
    b = B()
    assert show(b.a(1, [3]), b.b(1, 2), b.d(1, k=3), b.h(y=3), C().h((), 3, "q")) == ("2 B12z1.5 B03 Bh()3 Ch()3")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_s7, test_s7.__name__)
