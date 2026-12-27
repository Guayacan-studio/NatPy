# natpy-test: kind=case expect=run
# summary: dataclasses over classes that inherit a dataclass's constructor, generic ones included;
#   ordered dataclasses and value types held as objects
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


@dataclass(order=True)
class DOb:
    a: int
    b: str


@dataclass(order=True)
class EOb(DOb):
    c: int


class FOb(DOb):
    pass


@dataclass
class NOb:
    a: int


@dataclass(order=True)
class WOb[T]:
    a: T


class WIOb(WOb[int]):
    pass


@dataclass(order=True)
class POb:
    a: object


@value_type
@dataclass(frozen=True, order=True)
class VOb:
    a: int


@value_type
class UOb:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a

    def __lt__(self, o: UOb) -> bool:
        return self.a < o.a


def cmp_ob(x: object, y: object) -> str:
    out = ""
    try:
        out += str(x < y)
    except TypeError as e:
        out += str(e)
    try:
        out += str(x <= y)
    except TypeError as e:
        out += " TE"
    try:
        out += str(x > y)
    except TypeError as e:
        out += " TE"
    try:
        out += str(x >= y)
    except TypeError as e:
        out += " TE"
    return out


def test_ob_added() -> None:
    assert show(cmp_ob(DOb(1, "b"), DOb(1, "c"))) == ("TrueTrueFalseFalse")
    assert show(cmp_ob(EOb(1, "b", 2), EOb(1, "b", 1))) == ("FalseFalseTrueTrue")
    assert show(cmp_ob(DOb(1, "b"), EOb(1, "c", 2))) == (
        "'<' not supported between instances of 'DOb' and 'EOb' TE TE TE"
    )
    assert show(cmp_ob(EOb(1, "b", 2), DOb(1, "c"))) == (
        "'<' not supported between instances of 'EOb' and 'DOb' TE TE TE"
    )
    assert show(cmp_ob(FOb(1, "b"), FOb(1, "c"))) == ("TrueTrueFalseFalse")
    assert show(cmp_ob(FOb(1, "b"), DOb(1, "c"))) == ("'<' not supported between instances of 'FOb' and 'DOb' TE TE TE")
    assert show(cmp_ob(NOb(1), NOb(2))) == ("'<' not supported between instances of 'NOb' and 'NOb' TE TE TE")
    assert show(cmp_ob(DOb(1, "b"), 3)) == ("'<' not supported between instances of 'DOb' and 'int' TE TE TE")
    assert show(cmp_ob(POb(DOb(1, "a")), POb(DOb(2, "a")))) == ("TrueTrueFalseFalse")
    assert show(cmp_ob(VOb(1), VOb(2))) == ("TrueTrueFalseFalse")
    assert show(cmp_ob(UOb(1), UOb(2))) == ("True TEFalse TE")
    xs: list[object] = [DOb(2, "a"), DOb(1, "z"), DOb(1, "b")]
    assert show(sorted(xs)) == ("[DOb(a=1, b='b'), DOb(a=1, b='z'), DOb(a=2, b='a')]")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_d, test_d.__name__)
    registry.add_test_method(test_ob_added, test_ob_added.__name__)
