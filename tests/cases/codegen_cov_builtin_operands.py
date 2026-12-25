# natpy-test: kind=case expect=run
# summary: builtins on every kind of operand: enum members read as the int or str they are, everything as an `object`, a
#   class as a value, bools as numbers, and an empty tuple or an iterable of pairs handed to a generic
# exercises: 05-stdlib/builtins.md, 01-type-system/value-vs-reference.md, 01-type-system/generics.md
from __future__ import annotations

import math
from collections import OrderedDict
from collections.abc import Iterable, Iterator
from enum import Enum, IntEnum, StrEnum

from test_registry import ITestRegistry


class Level(IntEnum):
    LOW = 1
    HIGH = 3


class Mode(StrEnum):
    READ = "read"


class Color(Enum):
    RED = 1


class Plain:
    pass


def test_enum_members_as_numbers() -> None:
    x = Level.HIGH
    print(abs(x), round(x), round(x, 1), pow(x, 2), pow(2, x), chr(x + 62), chr(Level.HIGH), math.floor(x), math.ceil(x))
    print(pow(True, 2), pow(2, True), chr(True), round(True), abs(True), pow(x, 2.0), max(x, Level.LOW) == 3)


def test_enum_members_as_text() -> None:
    m = Mode.READ
    print(m[0], m[-1], m[1:], m[::-1], "ea" in m, "x" not in m, list(m), sorted(m), [c for c in m], [*m], "-".join(m))
    print(list(reversed(m)), list(enumerate(m))[0], min(m), any(m), len(set(m)), next(iter(m)), tuple(m)[2])


def make() -> Color:
    print("made")
    return Color.RED


def test_everything_is_an_object(n: int | None = None) -> None:
    held: list[object] = [1, "a", Color.RED, (1, 2), Plain()]
    print([isinstance(h, object) for h in held], isinstance(make(), object), isinstance(Level.LOW, object))
    print(isinstance(Color.RED, (int, object)), isinstance(n, object), isinstance(None, object))
    for h in held:
        print(isinstance(h, object), end=" ")
    print()


def test_class_values(cls: type[Plain] = Plain) -> None:
    print(callable(cls), callable(Plain()), cls.__class__.__name__, cls.__name__, Plain().__class__ is cls)


def pairs() -> Iterator[tuple[str, int]]:
    yield "a", 1


class Table(Iterable[tuple[int, str]]):
    def __iter__(self) -> Iterator[tuple[int, str]]:
        yield 1, "x"


def swap[A, B](items: Iterable[tuple[A, B]]) -> list[tuple[B, A]]:
    return [(b, a) for a, b in items]


def test_pairs_and_empty_tuples() -> None:
    d = {"k": 1.5}
    print(dict(pairs()), dict([("a", 1)]), dict(d.items()), len(dict(Table())), swap(pairs()), swap(d.items()), dict(((1, 2),)))
    print(len(dict(())), len(dict([])), OrderedDict([(1, 2)]), dict(zip("a", [1])), dict(enumerate("a")), swap((x, x) for x in (1,)))
    e: tuple[()] = ()
    print(sorted(e), len(tuple(e)), len(set(e)), list(e), any(e), all(e), len(dict(e)), sorted(set(e)), sorted(frozenset(e)))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_enum_members_as_numbers, test_enum_members_as_numbers.__name__)
    registry.add_test_method(test_enum_members_as_text, test_enum_members_as_text.__name__)
    registry.add_test_method(test_everything_is_an_object, test_everything_is_an_object.__name__)
    registry.add_test_method(test_class_values, test_class_values.__name__)
    registry.add_test_method(test_pairs_and_empty_tuples, test_pairs_and_empty_tuples.__name__)
