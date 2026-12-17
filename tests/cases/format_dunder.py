# natpy-test: kind=case expect=run
# summary: user-defined __format__ (reference class, inherited, @value_type, object-typed slot)
#   reached from format(), f-strings (incl. a spec-less {x}) and str.format(); Enum/IntEnum/StrEnum
#   format specs (IntEnum/StrEnum format their value, Enum its str()); classes without __format__
#   reject a non-empty spec with TypeError.
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum, IntEnum, StrEnum
from natpy import value_type
from test_registry import ITestRegistry


class Color(Enum):
    RED = 1


class Num(IntEnum):
    ONE = 1
    BIG = 1234


class Tag(StrEnum):
    A = "a"


class Money:
    cents: int

    def __init__(self, cents: int) -> None:
        self.cents = cents

    def __format__(self, spec: str) -> str:
        if spec == "":
            return str(self.cents / 100)
        return "$" + format(self.cents / 100, spec)

    def __str__(self) -> str:
        return "Money"


class Tip(Money):
    pass


@value_type
@dataclass
class Point:
    x: int
    y: int

    def __format__(self, spec: str) -> str:
        return "(" + format(self.x, spec) + ", " + format(self.y, spec) + ")"


class Plain:
    pass


def test_user_format() -> None:
    m: Money = Money(1234)
    assert format(m, ".2f") == "$12.34"
    assert f"{m}|{m:,.1f}|{m!s}" == "12.34|$12.3|Money"
    assert "{0}|{0:.0f}|{0!s}".format(m) == "12.34|$12|Money"
    t: Tip = Tip(5)
    assert f"{t:.3f}" == "$0.050"
    o: object = Tip(250)
    assert format(o, ".1f") == "$2.5"
    assert "{:>6}".format(o) == "$   2.5"
    p: Point = Point(1, 2)
    assert f"{p:03d}" == "(001, 002)"
    assert format(p) == "(1, 2)"


def test_enum_format() -> None:
    assert format(Color.RED, ">12") == "   Color.RED"
    assert f"{Color.RED}" == "Color.RED"
    assert format(Num.ONE, ">5") + format(Num.ONE, "#x") + f"{Num.BIG:,}" == "    10x11,234"
    assert f"{Num.ONE}|{Tag.A}|{Tag.A:^5}|" == "1|a|  a  |"


def test_default_format_rejects_spec() -> None:
    raised: bool = False
    try:
        format(Plain(), "x")
    except TypeError as e:
        raised = str(e) == "unsupported format string passed to Plain.__format__"
    assert raised


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_user_format, test_user_format.__name__)
    registry.add_test_method(test_enum_format, test_enum_format.__name__)
    registry.add_test_method(test_default_format_rejects_spec, test_default_format_rejects_spec.__name__)
