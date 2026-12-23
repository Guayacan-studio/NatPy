# natpy-test: kind=case expect=run
# summary: Color['RED'] looks a member up by name, and an unknown name or value raises CPython's error
# exercises: 01-type-system/value-vs-reference.md

from __future__ import annotations

from enum import Enum, IntEnum, StrEnum

from test_registry import ITestRegistry


class Kind(Enum):
    NUM = "num"
    OP = "op"


class Lv(IntEnum):
    LO = 1
    HI = 5


class Tag(StrEnum):
    A = "a"


def by_name(n: str) -> Kind:
    return Kind[n]


def test_enum_lookup_by_name() -> None:
    print(Kind["OP"], Kind["NUM"].value, by_name("OP") is Kind.OP, by_name("NUM").name)
    print(Lv["HI"] + 1, Lv["LO"] == Lv.LO, Tag["A"] + "!", len(Tag["A"]))
    try:
        print(by_name("ZZ"))
    except KeyError as e:
        print("KeyError", e)
    try:
        print(Lv["ZZ"])
    except KeyError as e:
        print("KeyError", e)
    try:
        print(Kind("zz"))
    except ValueError as e:
        print("ValueError", e)
    try:
        print(Lv(9))
    except ValueError as e:
        print("ValueError", e)
    try:
        print(Tag("q"))
    except ValueError as e:
        print("ValueError", e)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_enum_lookup_by_name, test_enum_lookup_by_name.__name__)
