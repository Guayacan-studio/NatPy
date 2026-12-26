# natpy-test: kind=case expect=run
# summary: dataclasses over classes that inherit a dataclass's constructor, generic ones included
# exercises: 01-type-system/classes-inheritance.md §5a
from __future__ import annotations

from dataclasses import dataclass, field

from natpy import value_type
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


@dataclass
class A:
    a: int
    f: list[int] = field(default_factory=list)


@dataclass(init=False)
class B(A):
    b: int = 3


@dataclass
class Z(B):
    z: int = 1


class C(A):
    pass


@dataclass
class D(C):
    d: int = 4


class C2(B):
    pass


@dataclass
class E:
    x: int = 1

    def __init__(self) -> None:
        self.x = 5


@dataclass
class F(E):
    y: int = 2


@dataclass
class A3:
    a: int

    def __post_init__(self) -> None:
        self.a += 1


class C3(A3):
    pass


@dataclass
class D3(C3):
    d: int = 4


@dataclass(order=True)
class Ord:
    a: int

    def __repr__(self) -> str:
        return "Ord"


@dataclass(eq=False, repr=False)
class Pl:
    a: int


@dataclass(unsafe_hash=True)
class Uh:
    a: int


@dataclass
class G[T]:
    a: T
    b: int = 2


class G1[T](G[T]):
    pass


class G2(G[int]):
    pass


@dataclass
class G4[T](G1[T]):
    c: int = 9


class Ab:
    k: int = 1


@dataclass
class Dk(Ab):
    k: int = 7
    f: list[int] = field(default_factory=lambda: [1])


class Kl(Dk):
    k: int = 8


def test_d() -> None:
    d = D(1)
    d.f.append(2)
    assert show(
        Z(1).z,
        A(1),
        C(1),
        d,
        F(),
        D3(1),
        D3(1).d,
        C3(4),
        Ord(1),
        Ord(1) < Ord(2),
        Pl(1).a,
        hash(Uh(1)) == hash(Uh(1)),
        G("a"),
        G1("b").a,
        G2(3).a,
        G4("z"),
        Dk(),
        Dk(3),
        Kl().k,
    ) == (
        "1 A(a=1, f=[]) C(a=1, f=[]) D(a=1, f=[2], d=4) F(x=1, y=2) D3(a=2, d=4) 4 C3(a=5) Ord True 1 True "
        "G(a='a', b=2) b 3 G4(a='z', b=2, c=9) Dk(k=7, f=[1]) Dk(k=3, f=[1]) 7"
    )


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_d, test_d.__name__)
