# natpy-test: kind=case expect=run
# summary: operands of a subclass, of a bounded type parameter and None for dunders that take A | None, called by name, in
#   place and reflected, on classes, generic classes and value types; the starting values of fields that a class
#   without __init__ adds to a dataclass; exceptions with a mixin whose __init__ comes before or after theirs; enum
#   methods with union parameters; generators that override overloaded methods
# exercises: 03-semantics/operators-dunders.md §3, 01-type-system/classes-inheritance.md §4c, 02-runtime-library/exceptions.md §5
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from enum import Enum
from typing import overload

from natpy import value_type
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class AOp:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __add__(self, o: AOp | None) -> AOp:
        return AOp(self.n + (100 if o is None else o.n))

    def __iadd__(self, o: AOp | None) -> AOp:
        self.n += 1000 if o is None else o.n
        return self

    def __sub__(self, o: object | None) -> str:
        return f"{self.n} {o is None}"


class DOp(AOp):
    pass


def test_sub_operands() -> None:
    x = AOp(1)
    x += DOp(4)
    y: AOp | None = None
    assert show((DOp(1) + DOp(2)).n, x.n, (AOp(1) + DOp(2)).n, (DOp(1) + AOp(2)).n, (DOp(1) + y).n) == ("3 5 3 3 101")
    x += None
    assert show(x.n, (AOp(1) + None).n, (DOp(1) + None).n, AOp(1) - None, DOp(1) - DOp(1), AOp(1) - 3) == (
        "1005 101 101 1 True 1 False 1 False"
    )


class GGen[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __add__(self, o: GGen[T] | None) -> str:
        return "none" if o is None else f"{self.v}+{o.v}"

    def __radd__(self, o: str | None) -> str:
        return f"{o}r{self.v}"

    def __truediv__(self, o: GGen[T] | None) -> str:
        return "none" if o is None else f"{self.v}/{o.v}"

    def __imul__(self, o: GGen[T] | None) -> GGen[T]:
        return self if o is None else o


class HGen[T](GGen[T]):
    pass


class IGen(GGen[int]):
    pass


@value_type
class VGen:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def __radd__(self, o: VGen | None) -> int:
        return self.x * (10 if o is None else o.x)

    def __add__(self, o: VGen | None) -> int:
        return self.x + (100 if o is None else o.x)


class WGen[T]:
    def __add__(self, *, o: int = 1) -> int:
        return o

    def __rmul__(self, *, o: int = 1) -> int:
        return o


def test_generic_operands() -> None:
    assert show(WGen[int]().__add__(o=3), WGen[int]().__rmul__(), None + VGen(5)) == ("3 1 50")
    h = HGen(4)
    h2: GGen[int] = HGen(5)
    assert show(
        HGen(4) + HGen(6),
        HGen(4) + GGen(6),
        GGen(4) + HGen(6),
        HGen("a") + None,
        GGen(1) + None,
        None + GGen(2),
        "x" + HGen(3),
    ) == ("4+6 4+6 4+6 none none Noner2 xr3")
    assert show(HGen(4) / HGen(6), GGen(4) / IGen(6), IGen(4) / None, IGen(1) + IGen(2), IGen(1) + h) == (
        "4/6 4/6 none 1+2 1+4"
    )
    h2 *= HGen(9)
    assert show(h2.v) == ("9")
    h2 *= None
    assert show(h2.v, VGen(1) + None, VGen(1) + VGen(2)) == ("9 101 3")


class A:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __truediv__(self, o: A | None) -> int:
        return 100 if o is None else self.n * 10 + o.n

    def __iadd__(self, o: A | None) -> A:
        self.n += 1000 if o is None else o.n
        return self


class B(A):
    pass


def div[T: A](a: T, b: T, c: B) -> str:
    return f"{a / b} {a / c} {a / None} {c / a}"


def main_a(a: A, b: B) -> int:
    a += b
    a += None
    return a.n


def test_bounded_operands() -> None:
    assert show(div(A(1), A(2), B(3)), div(B(1), B(2), B(3)), main_a(A(1), B(2))) == ("12 13 100 31 12 13 100 31 1003")


class Named:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __truediv__(self, o: Named | None) -> int:
        return 100 if o is None else self.n * 10 + o.n


@value_type
class NamedVal:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __truediv__(self, o: NamedVal | None) -> int:
        return 100 if o is None else self.n * 10 + o.n


class NamedOf[T]:
    def __truediv__(self, o: T | None) -> str:
        return f"{o}"

    def __floordiv__[U](self, o: U) -> str:
        return f"{o}"

    def again(self, i: T) -> str:
        return self / i


def named(a: Named, b: Named | None, v: NamedVal, w: NamedVal | None, g: NamedOf[int], i: int, j: int | None) -> str:
    return f"{a / a} {a / b} {v / v} {v / w} {g / i} {g / j} {g / None} {g // i} {g.again(i)}"


def test_named_operands() -> None:
    assert show(
        named(Named(1), None, NamedVal(2), None, NamedOf(), 3, None),
        named(Named(1), Named(2), NamedVal(2), NamedVal(3), NamedOf(), 3, 4),
    ) == ("11 100 22 100 3 None None 3 3 11 12 22 23 3 4 None 3 3")


@value_type
class VRefl:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def __radd__(self, o: VRefl) -> int:
        return self.x * o.x

    def __add__(self, o: VRefl) -> int:
        return self.x + o.x


@value_type
class KVRefl:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def __rmul__(self, *, o: int = 2) -> int:
        return self.x * o


@value_type
class OnlyRefl:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def __radd__(self, o: OnlyRefl | None) -> int:
        return self.x * (10 if o is None else o.x)


def test_reflected_values() -> None:
    assert show(VRefl(1) + VRefl(2), KVRefl(3).__rmul__(), KVRefl(3).__rmul__(o=5)) == ("3 6 15")
    assert show(None + OnlyRefl(4)) == ("40")


class NodeField:
    n: int = 3


@dataclass
class AField:
    x: int
    y: int = 2


class BField(AField):
    z: int = 5
    y: int = 9


class CField(BField):
    w: str = "w"
    node: NodeField | None = None
    items: list[int]
    od: OrderedDict[str, int] | None = None


@dataclass
class ZField:
    x: int = 1


class DField(ZField):
    z: int = 5
    s: str = "s"


class GField[T](ZField):
    v: T | None = None
    k: int = 8


class PlainField:
    q: int = 1


@dataclass
class OverField(PlainField):
    r: int
    u: list[int] = field(default_factory=list)


class StartField(OverField):
    q: int = 2
    r: int = 9
    p: int = 3


def test_inherited_fields() -> None:
    b = BField(1)
    c = CField(4, 5)
    assert show(
        b.x,
        b.z,
        BField(1, 3).z,
        CField(4).w,
        c.z,
        c.node is None,
        DField().z,
        DField(3).s,
        DField(3).x,
        GField[int]().k,
        GField[str](2).v,
    ) == ("1 5 5 w 5 True 5 s 3 8 None")
    e = StartField(4)
    assert show(b.y, e.q, e.r, e.p, e.u, OverField(5).q) == ("2 2 4 3 [] 1")
    c.items = [1]
    assert show(c.items) == ("[1]")


class ENum(Enum):
    A = 1
    B = 2

    def m(self, x: int | str) -> str:
        return f"{self.name}{x}"

    def r(self, x: int | str) -> str:
        return self.m(x) + self.st(x)

    @staticmethod
    def st(x: int | str) -> str:
        return f"s{x}"

    @classmethod
    def cm(cls, x: int | str) -> str:
        return f"c{x}"


def test_enum_unions() -> None:
    assert show(
        ENum.A.m(1), ENum.B.m("q"), ENum.st(2), ENum.st("z"), ENum.cm(1), ENum.cm("w"), ENum.A.r(1), ENum.A.r("r")
    ) == ("A1 Bq s2 sz c1 cw A1s1 Arsr")


class MixExc:
    def __init__(self, k: int = 7) -> None:
        print("mix", k)


class FirstExc(MixExc, ValueError):
    pass


class SecondExc(ValueError, MixExc):
    pass


class SubExc(SecondExc):
    pass


class ThreeExc(FirstExc):
    def __init__(self) -> None:
        super().__init__(3)


class FourExc(SecondExc):
    def __init__(self) -> None:
        super().__init__("four", 4)


class TaggedExc(KeyError, MixExc):
    tag: str = "t"


def caught(make: Callable[[], ValueError]) -> str:
    try:
        raise make()
    except ValueError as e:
        return f"{type(e).__name__} {isinstance(e, MixExc)} {e.args}"


def test_exception_mixins() -> None:
    assert show(caught(lambda: FirstExc(4)), caught(lambda: SubExc("raised", 2))) == (
        "FirstExc True (4,) SubExc True ('raised', 2)"
    )
    ThreeExc()
    assert show(
        repr(SecondExc("a", 1)),
        repr(SubExc("z")),
        FirstExc().args,
        FourExc().args,
        repr(TaggedExc("k")),
        TaggedExc("k").tag,
    ) == ("SecondExc('a', 1) SubExc('z') () ('four', 4) TaggedExc('k') t")


class AIt:
    it: Iterator[int]

    def __init__(self) -> None:
        self.it = iter([9])

    def g(self, x: int | str) -> Iterator[int]:
        if isinstance(x, str):
            if x == "bad":
                raise ValueError(x)
        return self.it

    @overload
    def h(self, x: int) -> Iterator[int]: ...
    @overload
    def h(self, x: str) -> Iterator[int]: ...
    def h(self, x: object) -> Iterator[int]:
        if isinstance(x, str):
            raise ValueError(x)
        return self.it


class BIt(AIt):
    def g(self, x: int | str) -> Iterator[int]:
        yield 1
        yield 2

    @overload
    def h(self, x: int) -> Iterator[int]: ...
    @overload
    def h(self, x: str) -> Iterator[int]: ...
    def h(self, x: object) -> Iterator[int]:
        return iter([3])


class CIt(AIt):
    def g(self, x: int | str) -> Iterator[int]:
        if isinstance(x, str):
            raise KeyError(x)
        yield 5


def use_iterators(a: AIt) -> str:
    return f"{list(a.g(1))} {list(a.g('q'))}"


def test_overloaded_iterators() -> None:
    assert show(use_iterators(AIt()), use_iterators(BIt()), list(BIt().h(1))) == ("[9] [] [1, 2] [1, 2] [3]")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_sub_operands, test_sub_operands.__name__)
    registry.add_test_method(test_generic_operands, test_generic_operands.__name__)
    registry.add_test_method(test_bounded_operands, test_bounded_operands.__name__)
    registry.add_test_method(test_named_operands, test_named_operands.__name__)
    registry.add_test_method(test_reflected_values, test_reflected_values.__name__)
    registry.add_test_method(test_inherited_fields, test_inherited_fields.__name__)
    registry.add_test_method(test_enum_unions, test_enum_unions.__name__)
    registry.add_test_method(test_exception_mixins, test_exception_mixins.__name__)
    registry.add_test_method(test_overloaded_iterators, test_overloaded_iterators.__name__)
