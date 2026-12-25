# natpy-test: kind=case expect=run
# summary: enum bases named through their module, object's constructor reached through bases without one, value-type chains, Final fields and calls in defaults
from __future__ import annotations

import enum
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Final

from natpy import value_type

from test_registry import ITestRegistry


class Color(enum.Enum):
    RED = 1
    GREEN = 2


class Level(enum.IntEnum):
    LOW = 1
    HIGH = 2


class Mode(enum.StrEnum):
    READ = "r"


def twice(level: enum.IntEnum) -> int:
    return level * 2


def name_of(member: enum.Enum) -> str:
    return member.name


def test_enums_named_through_their_module() -> None:
    assert name_of(Color.GREEN) == "GREEN"
    assert twice(Level.HIGH) == 4
    assert Mode.READ == "r"


class Shape(ABC):
    @abstractmethod
    def area(self) -> int: ...


class Plain:
    pass


class Square(Shape):
    side: int

    def __init__(self, side: int) -> None:
        super().__init__()
        self.side = side

    def area(self) -> int:
        return self.side * self.side


class Rooted(object):
    n: int

    def __init__(self) -> None:
        if True:
            super().__init__()
        self.n = 3


class OverPlain(Plain):
    n: int

    def __init__(self) -> None:
        super().__init__()
        self.n = 4


class OverSquare(Square):
    def __init__(self) -> None:
        super().__init__(5)


def test_super_init_that_reaches_object() -> None:
    assert Square(3).area() == 9
    assert Rooted().n == 3
    assert OverPlain().n == 4
    assert OverSquare().area() == 25


@value_type
@dataclass
class Point(object):
    x: int

    def doubled(self) -> int:
        return self.x * 2


@value_type
@dataclass
class Pixel(Point):
    y: int

    def total(self) -> int:
        return self.doubled() + self.y


@value_type
@dataclass
class Voxel(Pixel):
    z: int

    def doubled(self) -> int:
        return self.x * 20


class Drawn[T](ABC):
    @abstractmethod
    def draw(self) -> T: ...


@value_type
@dataclass
class Dot(Drawn[int]):
    x: int

    def draw(self) -> int:
        return self.x


def test_value_type_over_an_instantiated_interface() -> None:
    assert Dot(3).draw() == 3


def test_value_type_chain() -> None:
    assert Pixel(2, 3).total() == 7
    assert Voxel(2, 3, 4).doubled() == 40


class Limits:
    low: Final[int]
    high: Final[int]
    seen: int

    def __init__(self, low: int) -> None:
        self.low, self.high = low, low + 10
        self.seen = self.low

    @staticmethod
    def default() -> Limits:
        return Limits(1)

    def see(self) -> int:
        self.seen += self.high
        return self.seen


def test_final_fields_unpacked_once() -> None:
    limits = Limits.default()
    assert limits.see() == 12
    assert (limits.low, limits.high) == (1, 11)


class Chain[T]:
    v: int
    next: Chain[T] | None

    def __init__(self, v: int) -> None:
        self.v = v
        self.next = None

    def same(self, other: Chain) -> bool:
        return self is other

    def older(self, other: Chain | None) -> bool:
        return other is None


def test_own_generic_class_without_arguments() -> None:
    a = Chain[int](1)
    assert a.same(a) and a.older(None) and not a.older(a)


def scaled(a: int, b: int = 2, /, c: int = 3) -> int:
    return a * 100 + b * 10 + c


class Factory:
    @staticmethod
    def of(a: int, b: int = 1) -> int:
        return a * 10 + b

    @classmethod
    def made(cls, a: int, b: int = 1) -> int:
        return a * 10 - b


def defaulted(a: int = scaled(1, c=5), b: int = Factory.of(2, b=3), c: int = Factory.made(b=4, a=2)) -> list[int]:
    return [a, b, c]


@dataclass
class Record:
    key: int = field(default_factory=lambda: scaled(2, c=7))
    square: Square = field(default_factory=lambda: Square(side=2))


def test_calls_in_defaults() -> None:
    assert defaulted() == [125, 23, 16]
    record = Record()
    assert record.key == 227
    assert record.square.area() == 4


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_enums_named_through_their_module, test_enums_named_through_their_module.__name__)
    registry.add_test_method(test_super_init_that_reaches_object, test_super_init_that_reaches_object.__name__)
    registry.add_test_method(test_value_type_chain, test_value_type_chain.__name__)
    registry.add_test_method(test_final_fields_unpacked_once, test_final_fields_unpacked_once.__name__)
    registry.add_test_method(test_calls_in_defaults, test_calls_in_defaults.__name__)
    registry.add_test_method(test_own_generic_class_without_arguments, test_own_generic_class_without_arguments.__name__)
    registry.add_test_method(test_value_type_over_an_instantiated_interface, test_value_type_over_an_instantiated_interface.__name__)
