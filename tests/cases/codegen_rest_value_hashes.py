# natpy-test: kind=case expect=run
# summary: hashes of frozen value types over enums, nested tuples, None and user hashes; comparisons with another class
# exercises: 01-type-system/dataclasses.md, 03-semantics/operators-dunders.md §8
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntEnum

from natpy import value_type
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class C(Enum):
    A = 1


class I(IntEnum):
    A = 1


@value_type
@dataclass(frozen=True)
class P:
    a: int
    b: tuple[int, C]
    c: C
    d: I


@value_type
@dataclass(frozen=True)
class Q:
    p: P
    q: tuple[P, str]


@value_type
@dataclass(frozen=True)
class N:
    p: tuple[P, None]
    o: object
    f: float


@value_type
@dataclass(frozen=True)
class M0:
    n: tuple[None, int]


@value_type
@dataclass(frozen=True)
class M:
    n: N
    t: tuple[N, int]


@value_type
@dataclass(frozen=True)
class H:
    x: int

    def __hash__(self) -> int:
        if self.x > 100:
            raise ValueError("x")
        return self.x


@value_type
@dataclass(frozen=True)
class H2:
    h: H
    t: tuple[H, int]


@value_type
@dataclass(frozen=True)
class H3:
    h: H2
    x: int


@value_type
@dataclass(frozen=True)
class G[T]:
    t: T
    u: tuple[T, int]


@value_type
@dataclass(frozen=True)
class F:
    f: float
    g: tuple[float, int]
    h: tuple[int, tuple[float, int]]


class Other:
    pass


@value_type
class Cmp:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a

    def __gt__(self, o: Cmp) -> bool:
        return self.a > o.a

    def __ge__(self, o: object) -> bool:
        return True


@value_type
class Cmp2:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a

    def __gt__(self, o: Cmp) -> bool:
        return self.a > o.a

    def __ge__(self, o: int) -> bool:
        return self.a > o


@value_type
@dataclass
class DP:
    pass


def test_c() -> None:
    p = P(1, (2, C.A), C.A, I.A)
    assert show(
        len({M0((None, 1))}),
        len({p}),
        len({Q(p, (p, "a"))}),
        len({H3(H2(H(1), (H(2), 3)), 1)}),
        len({G(1, (2, 3))}),
        len({G("a", ("b", 3))}),
        len({F(1.0, (2.0, 3), (1, (2.0, 3)))}),
    ) == ("1 1 1 1 1 1 1")
    assert show(Cmp(1) < Cmp(2), Cmp(1) <= Cmp(2), Cmp2(3) > Cmp(1), Cmp2(3) >= 2) == ("True True True True")
    xs = [F(1.0, (2.0, 3), (1, (2.0, 3)))]
    assert show(xs[0] in xs, F(1.0, (2.0, 3), (1, (2.0, 3))) == xs[0]) == ("True True")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_c, test_c.__name__)
