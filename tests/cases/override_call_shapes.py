# natpy-test: kind=case expect=run
# summary: an override with more or wider parameters than the method it overrides (defaults, *args, **kwargs,
#   keyword-only, wider types) is reached through the base, at every level, for methods, setters, abstract methods,
#   protocols, generics, generators, several bases and dunders
# exercises: 01-type-system/classes-inheritance.md, 03-semantics/generic-variance.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from test_registry import ITestRegistry


class A:
    def f(self, x: int) -> str:
        return f"A{x}"

    def run(self) -> str:
        return self.f(1)


class Default(A):
    def f(self, x: int, y: int = 2) -> str:
        return f"D{x}{y}"


class Rest(A):
    def f(self, x: int, *rest: int) -> str:
        return f"R{x}{len(rest)}"


class Keyword(A):
    def f(self, x: int, *, k: int = 5) -> str:
        return f"K{x}{k}"


class OwnDefault(A):
    def f(self, x: int = 7) -> str:
        return f"O{x}"


class Float(A):
    def f(self, x: float) -> str:
        return f"F{x > 0}"


class Object(Float):
    def f(self, x: object) -> str:
        return f"G{x}"


class Everything(A):
    def f(self, *args: object, **kwargs: object) -> str:
        return f"E{args[0]}{len(args)}{len(kwargs)}"


class Deeper(Default):
    def f(self, x: int, y: int = 2, *, z: str = "z") -> str:
        return f"{z}{super().f(x, y)}{super().run()[0:1]}" if x > 1 else z


def test_through_base() -> None:
    xs: list[A] = [Default(), Rest(), Keyword(), OwnDefault(), Float(), Object(), Everything(), Deeper()]
    assert [x.f(3) for x in xs] == ["D32", "R30", "K35", "O3", "FTrue", "G3", "E310", "zD32z"]
    assert [x.run() for x in xs] == ["D12", "R10", "K15", "O1", "FTrue", "G1", "E110", "z"]


def test_through_own_class() -> None:
    n = 3
    f = Float()
    g = Object()
    assert [f.f(3), f.f(2.5), f.f(True), f.f(n), f.f(-1.5)] == ["FTrue", "FTrue", "FTrue", "FTrue", "FFalse"]
    assert [g.f(3), g.f("s"), g.f(n)] == ["G3", "Gs", "G3"]
    assert Rest().f(1, 2, 3) == "R12" and OwnDefault().f() == "O7" and Deeper().f(2, z="q") == "qD22z"
    d: Default = Deeper()
    assert d.f(1, 8) == "z" and Default().f(4, 5) == "D45"
    bound = Default().f
    assert bound(6, 1) == "D61"
    assert A.f(Default(), 9) == "A9"


class Shape:
    pass


class Square(Shape):
    pass


class Node:
    def f(self, x: Shape) -> str:
        return "A"

    def g(self, x: Square) -> Shape:
        return x

    def n(self) -> int:
        return 1

    def d(self, x: int, y: int = 5) -> str:
        return f"A{x}{y}"

    def opt(self, x: str) -> str:
        return x


class Mid(Node):
    log: list[str] = []

    def f(self, x: Shape | None = None) -> str:
        return "B" + ("N" if x is None else "S") + super().f(Shape())

    def g(self, x: Shape, *more: Shape) -> Square:
        return Square()

    def n(self, k: int = 3) -> int:
        return k + super().n()

    def d(self, x: int, y: int = 5, z: float = 1.5) -> str:
        return f"B{x}{y}{z}" + super().d(x)

    def opt(self, x: str | None, *a: object, **k: object) -> str:
        return f"{x}{len(a)}{len(k)}"


class Low(Mid):
    def f(self, x: Shape | None = None) -> str:
        return "C" + super().f(x)

    def n(self, k: int = 3) -> int:
        return 100 + super().n(k)

    def d(self, x: int, y: int = 5, z: float = 1.5, *, w: bool = True) -> str:
        return f"C{x}{y}{z}{w}" + super().d(x, y, z)


class Cached(Node):
    @lru_cache
    def n(self, k: int = 3) -> int:
        return k * 7


def describe(a: Node) -> str:
    return f"{a.f(Shape())} {type(a.g(Square())).__name__} {a.n()} {a.d(1)} {a.d(1, 2)} {a.opt('o')}"


def test_levels_and_types() -> None:
    assert describe(Node()) == "A Square 1 A15 A12 o"
    assert describe(Mid()) == "BSA Square 4 B151.5A15 B121.5A15 o00"
    assert describe(Low()) == "CBSA Square 104 C151.5TrueB151.5A15 C121.5TrueB121.5A15 o00"
    assert Node().n() == 1 and Cached().n() == 21 and Cached().n(1) == 7
    c: Node = Cached()
    assert c.n() == 21
    assert Mid().f() == "BNA" and Low().n(9) == 110 and Mid().opt(None, 1, 2, z=3) == "None21"


class Contract(ABC):
    @abstractmethod
    def f(self, x: int) -> str: ...


class Wider(Contract):
    @abstractmethod
    def f(self, x: int, y: int = 2) -> str: ...


class Concrete(Wider):
    def f(self, x: int, y: int = 2, *, k: str = "k") -> str:
        return f"J{x}{y}{k}"


class Speaks(Protocol):
    def f(self, x: int) -> str: ...


class Speaker(Speaks):
    def f(self, x: int, seen: list[int] = []) -> str:
        seen.append(x)
        return f"Q{x}{len(seen)}"


class M1:
    def f(self, x: int) -> str:
        return "M1"


class M2:
    def f(self, x: int, y: int) -> str:
        return "M2"


class Both(M1, M2):
    def f(self, x: int, y: int = 9) -> str:
        return f"X{x}{y}"


def test_abstract_protocol_and_two_bases() -> None:
    i: Contract = Concrete()
    w: Wider = Concrete()
    assert [i.f(1), w.f(1), w.f(1, 7), Concrete().f(1, k="z")] == ["J12k", "J12k", "J17k", "J12z"]
    s: Speaks = Speaker()
    assert [s.f(3), s.f(4), Speaker().f(5, [1, 2])] == ["Q31", "Q42", "Q53"]
    m1: M1 = Both()
    m2: M2 = Both()
    assert [m1.f(1), m2.f(1, 2), Both().f(4)] == ["X19", "X12", "X49"]


class Base[T]:
    def put(self, x: T) -> str:
        return "base"

    def get(self, k: int) -> T | None:
        return None


class Sub[T](Base[T]):
    def put(self, x: T, times: int = 2) -> str:
        return f"sub{times}"

    def get(self, k: int, d: T | None = None) -> T | None:
        return d


class Leaf(Sub[str]):
    def put(self, x: str, times: int = 2, *, loud: bool = False) -> str:
        return f"leaf{x}{times}{loud}" + super().put(x)


@dataclass
class DA:
    v: int

    def scale(self, n: int) -> int:
        return self.v * n


@dataclass
class DB(DA):
    w: int = 1

    def scale(self, n: int, m: int = 10) -> int:
        return self.v * n * m


def test_generic_and_dataclass() -> None:
    b: Base[str] = Leaf()
    s: Sub[str] = Leaf()
    i: Base[int] = Sub[int]()
    assert [b.put("x"), s.put("y", 4), i.put(3)] == ["leafx2Falsesub2", "leafy4Falsesub2", "sub2"]
    assert b.get(1) is None and s.get(1, "d") == "d" and i.get(1) is None
    d: DA = DB(3)
    assert d.scale(2) == 60 and DB(3).scale(2, 1) == 6


class K:
    def f(self, *, k: int) -> int:
        return k

    def g(self, a: int, *, k: int = 2, j: int = 3) -> str:
        return f"{a}{k}{j}"


class K2(K):
    def f(self, *, k: int = 5) -> int:
        return k + 100

    def g(self, a: int, *, j: int = 3, k: int = 2, q: str = "q") -> str:
        return f"K2 {a}{k}{j}{q}"


class K4(K):
    def f(self, *, k: int) -> int:
        return -k

    def g(self, a: int, *, k: int = 7, j: int = 3) -> str:
        return f"K4 {a}{k}{j}"


class K3(K2):
    def g(self, a: int, j: int = 3, k: float = 2.0, q: str = "q") -> str:
        return f"K3 {a}{int(k)}{j}{q}"


def test_keyword_only() -> None:
    k: K = K2()
    assert k.f(k=1) == 101 and K2().f() == 105
    assert [k.g(1), k.g(1, j=8), K2().g(1, q="z", j=7)] == ["K2 123q", "K2 128q", "K2 127z"]
    k4: K = K4()
    assert [k4.g(1), k4.g(1, k=2)] == ["K4 173", "K4 123"] and k4.f(k=2) == -2
    k3: K2 = K3()
    assert [k3.g(1), k3.g(1, q="r"), k3.g(1, k=4)] == ["K3 123q", "K3 123r", "K3 143q"]


class Gen:
    def f(self, x: int) -> Iterator[int]:
        yield x

    def g(self, x: int) -> Iterator[int]:
        return iter([x])


class Gen2(Gen):
    def f(self, x: int, y: int = 2) -> Iterator[int]:
        yield x
        yield y

    def g(self, x: int, y: int = 2) -> Iterator[int]:
        yield x
        yield y


class Temp:
    _v: int = 1

    @property
    def v(self) -> int:
        return self._v

    @v.setter
    def v(self, x: int) -> None:
        self._v = x


class RoundedTemp(Temp):
    @property
    def v(self) -> int:
        return self._v

    @v.setter
    def v(self, x: float) -> None:
        self._v = int(x) + 10


def test_generators_and_setters() -> None:
    g: Gen = Gen2()
    assert list(g.f(1)) == [1, 2] and list(g.g(1)) == [1, 2] and list(Gen2().f(1, 5)) == [1, 5]
    r = RoundedTemp()
    t: Temp = r
    t.v = 3
    assert t.v == 13
    r.v = 2.5
    assert t.v == 12
    r.v = 4
    assert r.v == 14


class Box:
    log: list[str]

    def __init__(self) -> None:
        self.log = []

    def __enter__(self) -> int:
        return 1

    def __exit__(self, t: object, v: object, tb: object) -> None:
        self.log.append("exit Box")

    def __call__(self, x: int, *, k: int = 1) -> str:
        return "Box"

    def __getitem__(self, k: int) -> str:
        return "Box[]"

    def __setitem__(self, k: int, v: int) -> None:
        self.log.append("Box set")

    def __contains__(self, k: int) -> bool:
        return False


class SubBox(Box):
    def __exit__(self, *a: object) -> None:
        self.log.append(f"exit Sub{len(a)}")

    def __call__(self, x: int, y: int = 2, *, k: int = 1) -> str:
        return f"Sub{x}{y}{k}"

    def __getitem__(self, k: object) -> str:
        return f"Sub[{k}]"

    def __setitem__(self, k: object, v: int) -> None:
        self.log.append(f"Sub set {k}{v}")

    def __contains__(self, k: object) -> bool:
        return True


class NoArgs:
    def __call__(self) -> str:
        return "NA"


class AnyArgs(NoArgs):
    def __call__(self, *a: int, **k: int) -> str:
        return f"NB{len(a)}{len(k)}"


def test_dunders() -> None:
    s = SubBox()
    b: Box = s
    with b as n:
        assert n == 1
    assert [b(4), b(4, k=9), s(4), s(4, 5), s(4, 5, k=6), s(4, k=6)] == [
        "Sub421", "Sub429", "Sub421", "Sub451", "Sub456", "Sub426"]
    b[1] = 2
    s["q"] = 3
    s[4] = 3
    assert s.log == ["exit Sub3", "Sub set 12", "Sub set q3", "Sub set 43"]
    assert b[1] == "Sub[1]" and s["x"] == "Sub[x]" and 1 in b and "z" in s
    na: NoArgs = AnyArgs()
    assert [na(), AnyArgs()(), AnyArgs()(1, 2), AnyArgs()(1, z=2)] == ["NB00", "NB00", "NB20", "NB11"]


class Owner:
    def __secret(self) -> str:
        return "owner"

    @staticmethod
    def __mark() -> str:
        return "o"

    def reveal(self) -> str:
        return self.__secret() + self.__mark()


class Heir(Owner):
    def __secret(self, n: int) -> int:
        return n

    @staticmethod
    def __mark() -> str:
        return "h"

    def own(self) -> str:
        return str(self.__secret(4)) + self.__mark()


def test_private_methods() -> None:
    h = Heir()
    o: Owner = h
    assert h.reveal() == "ownero" and o.reveal() == "ownero" and h.own() == "4h"


class Area:
    def area(self, *xs: int, scale: int = 1) -> int:
        return sum(xs) * scale


class Margin(Area):
    def area(self, *xs: int, scale: int = 1, extra: int = 5) -> int:
        return sum(xs) * scale + extra


class Counting(Area):
    def area(self, *ys: int, scale: int = 2) -> int:
        return len(ys) * scale


def areas(a: Area) -> int:
    return a.area(1, 2, scale=3) * 100 + a.area() * 10 + a.area(4)


def test_variadic_overrides_with_their_own_shapes() -> None:
    assert areas(Area()) == 904
    assert areas(Margin()) == 1459
    assert areas(Counting()) == 602


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_through_base, test_through_base.__name__)
    registry.add_test_method(test_through_own_class, test_through_own_class.__name__)
    registry.add_test_method(test_levels_and_types, test_levels_and_types.__name__)
    registry.add_test_method(test_abstract_protocol_and_two_bases, test_abstract_protocol_and_two_bases.__name__)
    registry.add_test_method(test_generic_and_dataclass, test_generic_and_dataclass.__name__)
    registry.add_test_method(test_keyword_only, test_keyword_only.__name__)
    registry.add_test_method(test_generators_and_setters, test_generators_and_setters.__name__)
    registry.add_test_method(test_dunders, test_dunders.__name__)
    registry.add_test_method(test_private_methods, test_private_methods.__name__)
    registry.add_test_method(test_variadic_overrides_with_their_own_shapes, test_variadic_overrides_with_their_own_shapes.__name__)
