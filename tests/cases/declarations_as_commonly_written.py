# natpy-test: kind=case expect=run
# summary: `Literal[...]` annotations, an alias of `T | None` with a None default, `default_factory=module.Class`, a module
#   variable of an enum, `cls` of an enum's classmethods, `dict.update` with a display its
#   dict types, and a comprehension's own names inside a closure
# exercises: 03-semantics/type-aliases.md, 01-type-system/dataclasses.md, 01-type-system/classes-inheritance.md,
#   02-runtime-library/collections.md, 03-semantics/control-flow.md
from __future__ import annotations

import collections
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Literal

from test_registry import ITestRegistry

type Opt[T] = T | None
type MaybeInt = int | None


class Direction(Enum):
    NORTH = 1
    SOUTH = -1

    @classmethod
    def parse(cls, s: str) -> Direction | None:
        for d in cls:
            if d.name == s:
                return d
        return None

    @classmethod
    def make(cls, v: int) -> Direction:
        return cls(v)

    @classmethod
    def names(cls) -> list[str]:
        return [d.name for d in cls]

    @classmethod
    def default(cls) -> Direction:
        return cls.NORTH


heading: Direction = Direction.SOUTH


def test_enum_classmethods() -> None:
    assert heading is Direction.SOUTH
    assert Direction.parse("SOUTH") is Direction.SOUTH and Direction.parse("EAST") is None
    assert Direction.make(1) is Direction.default() and Direction.names() == ["NORTH", "SOUTH"]


def compare(a: int, b: int, how: Literal["lt", "gt"] = "lt") -> bool:
    return a < b if how == "lt" else a > b


def level(n: Literal[1, 2], d: Literal[Direction.NORTH] = Direction.NORTH, s: Literal["x", None] = None) -> int:
    return n * 10 + d.value + (0 if s is None else 100)


def test_literal_annotations() -> None:
    assert compare(1, 2) and not compare(1, 2, "gt")
    assert level(2) == 21 and level(1, s="x") == 111


def or_zero(d: MaybeInt = None) -> int:
    return d or 0


def first_or[T](xs: list[T], d: Opt[T] = None) -> Opt[T]:
    return xs[0] if xs else d


def test_optional_aliases() -> None:
    assert or_zero() == 0 and or_zero(2) == 2
    assert first_or([1]) == 1 and first_or([], 4) == 4


@dataclass
class State:
    n: int = 0
    d: collections.OrderedDict[str, int] = field(default_factory=collections.OrderedDict)
    lock: threading.Lock = field(default_factory=threading.Lock)


def test_qualified_factories() -> None:
    s = State()
    with s.lock:
        s.d["a"] = 1
    assert s.d["a"] == 1 and len(State().d) == 0


def test_update_with_a_display() -> None:
    fs: dict[str, Callable[[list[float]], float]] = {}
    fs.update({"a": lambda a: a[0], "b": lambda a: sum(a) / len(a)})
    assert fs["b"]([1.0, 2.0]) == 1.5
    lists: dict[str, list[int]] = {}
    lists.update({"x": []})
    lists.update([("y", [])])
    lists["x"].append(1)
    assert lists["x"] == [1] and lists["y"] == []
    maybe: dict[str, int | None] = {}
    maybe.update({"k": None, "j": 3})
    assert maybe["k"] is None and maybe["j"] == 3


def test_names_of_an_inner_comprehension() -> None:
    fs = [lambda: sum(i for i in range(3)) for i in range(2)]
    assert [f() for f in fs] == [3, 3]
    for n in range(2):
        g = lambda: [n for n in range(4)]
        assert g() == [0, 1, 2, 3]


def statements(d: dict[str, int], xs: list[int]) -> int:
    (1, 2)
    [1, "a"]
    {1: 2}
    {3}
    ...
    d["a"]: int = 3
    xs[+1]: int = 4
    return d["a"] + xs[+1]


def bools(a: bool, b: bool, o: object) -> list[bool]:
    return [a & b, a | b, a ^ b, True is o, o is not False, False is not o]


class Compass(IntEnum):
    N = 1
    S = 2


def loops(names: list[str], start: int) -> str:
    out = ""
    for i, name in enumerate(names, start):
        out += f"{i}{name}"
    for i, name in enumerate(names, start + 1):
        out += f"{i}{name}"
    d = Direction.SOUTH
    for d in Direction:
        out += d.name[0]
    for c in Compass:
        out += str(c)
    return out + d.name


def test_statements_and_loops() -> None:
    assert statements({}, [1, 2]) == 7
    assert bools(True, False, True) == [False, True, True, True, True, True]
    assert loops(["a", "b"], 2) == "2a3b3a4bNS12SOUTH"
    pair = (1, 2)
    assert type(pair).__name__ == "tuple"


def callable_values(f: Callable[[int], int] | None) -> int:
    boxed: object = lambda: 1
    g = f or (lambda q: q + 1)
    late: int
    late = 3
    b = 3 if boxed is not None and not False else 4
    xs: list[int] = [1, 2, 3, 4]
    xs[+1] = 7
    xs[1:3] = [9]
    xs[-1] += 2
    del xs[0]
    return g(1) + late + b + sum(xs)


def test_callable_values_and_late_locals() -> None:
    assert callable_values(None) == 23
    assert callable_values(lambda q: q * 10) == 31


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_enum_classmethods, test_enum_classmethods.__name__)
    registry.add_test_method(test_literal_annotations, test_literal_annotations.__name__)
    registry.add_test_method(test_optional_aliases, test_optional_aliases.__name__)
    registry.add_test_method(test_qualified_factories, test_qualified_factories.__name__)
    registry.add_test_method(test_update_with_a_display, test_update_with_a_display.__name__)
    registry.add_test_method(test_names_of_an_inner_comprehension, test_names_of_an_inner_comprehension.__name__)
    registry.add_test_method(test_statements_and_loops, test_statements_and_loops.__name__)
    registry.add_test_method(test_callable_values_and_late_locals, test_callable_values_and_late_locals.__name__)
