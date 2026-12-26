# natpy-test: kind=case expect=run
# summary: value types over a base: fields declared again, constructors inherited or written, generic ones, operators;
#   enums with generic and keyword-only methods
# exercises: 01-type-system/value-vs-reference.md §2
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from enum import Enum, IntEnum, StrEnum
from typing import Final

from natpy import value_type
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


@value_type
class NoInit:
    pass


@value_type
@dataclass
class VB:
    a: int
    b: int = 2


@value_type
@dataclass
class VC(VB):
    a: int = 5
    c: int = 3


@value_type
@dataclass
class VC2(VB):
    b: int = 7


@value_type
class VI:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a


@value_type
@dataclass
class VJ(VI):
    b: int = 4


@value_type
class VK(VI):
    pass


@value_type
class VP(VB):
    pass


@value_type
@dataclass
class VQ(VB):
    z: int = 0

    def __post_init__(self) -> None:
        self.z = self.a + self.b


@value_type
class VG[T](VB):
    def m(self) -> int:
        return self.a

    @classmethod
    def k(cls, x: T) -> T:
        return x

    def __del__(self) -> None:
        pass


@value_type
@dataclass(order=True)
class VO:
    a: int

    def __repr__(self) -> str:
        return "VO"


@value_type
class VL:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a

    def __gt__(self, o: VL) -> bool:
        return self.a > o.a

    def __lt__(self, o: VL) -> bool:
        return self.a < o.a

    def __ge__(self, o: int) -> bool:
        return self.a >= o


@value_type
class VC3:
    LIMIT: Final[int] = 3
    a: int

    def __init__(self, a: int) -> None:
        self.a = a


class Em(Enum):
    pass


class Mixed(Enum):
    A = 1
    B = "b"


class EM(Enum):
    A = 1

    def one(self, *, k: int = 1) -> int:
        return k

    def gen[T](self, t: T, *, k: int = 1) -> T:
        return t

    @staticmethod
    def st(x: int) -> int:
        return x

    @staticmethod
    def sg[T](x: T) -> T:
        return x


def test_x1() -> None:
    assert show(
        VB(1),
        VC(),
        VC2(1),
        VI(1).a,
        VK(3).a,
        VP(1).b,
        VQ(1).z,
        VG[int](1).m(),
        VG[str].k("a"),
        VO(1),
        VO(1) < VO(2),
        VL(1) < VL(2),
        VL(1) >= 1,
    ) == ("VB(a=1, b=2) VC(a=5, b=2, c=3) VC2(a=1, b=7) 1 3 2 3 1 a VO True True True")
    assert show(Mixed.A, Mixed.B.value, EM.A.one(k=3), EM.A.gen("t"), EM.st(3), EM.sg("g"), VC3(1).LIMIT) == (
        "Mixed.A b 3 t 3 g 3"
    )


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_x1, test_x1.__name__)
