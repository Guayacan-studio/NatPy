# natpy-test: kind=case expect=run
# summary: a non-empty container display as a parameter / dataclass-field default builds exactly
#   its elements (previously a list/set/dict default was emptied and a tuple default zeroed): list,
#   set, frozenset, dict, fixed and variable-length tuple, nested displays, None and object
#   elements, negative numbers, and an abstract Sequence/Iterable/Mapping slot (which gets the
#   display's own concrete type -- a tuple stays a tuple); a mutable one stays the single shared
#   default object CPython has.
# exercises: 03-semantics/functions-and-calls.md, 02-runtime-library/collections.md
from __future__ import annotations
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence, cast
from test_registry import ITestRegistry


@dataclass
class Event:
    pos: tuple[int, int] = (3, 4)
    scale: tuple[float, float] = (-1.5, 2.5)
    label: tuple[str, bool] = ("go", True)
    tags: Sequence[str] = ("a", "b")
    none: Sequence[int] = ()


def grow(xs: list[int] = [1, 2]) -> int:
    xs.append(9)
    return len(xs)


def describe(p: tuple[int, str] = (3, "x")) -> str:
    return str(p[0]) + p[1]


def mappings(d: dict[str, int] = {"a": 1, "b": -2}, s: set[int] = {5, 6, 5}, fs: frozenset[str] = frozenset()) -> int:
    return d["a"] + d["b"] + len(s) + len(fs)


def shapes(nested: list[list[int]] = [[1], []], opt: list[int | None] = [None, 1]) -> int:
    return len(nested[0]) + len(nested[1]) + len(opt)


def boxed(items: list[object] = [1, "a", 2.5]) -> str:
    return cast(str, items[1])


def var_tuple(t: tuple[int, ...] = (1, 2, 3)) -> int:
    return len(t) + t[2]


def repeated_key(d: dict[str, int] = {"k": 1, "k": 2}) -> int:
    return d["k"]


def abstract_views(
    seq: Sequence[int] = (1, 2, 3), it: Iterable[str] = ["x", "y"], m: Mapping[str, int] = {"k": 5}
) -> str:
    return repr(seq) + " " + ",".join(it) + " " + str(m["k"])


def test_parameter_display_defaults() -> None:
    assert describe() == "3x"
    assert describe((7, "y")) == "7y"
    assert mappings() == 1
    assert shapes() == 3
    assert boxed() == "a"
    assert var_tuple() == 6
    assert repeated_key() == 2
    assert abstract_views() == "(1, 2, 3) x,y 5"
    assert abstract_views([4]) == "[4] x,y 5"


def test_mutable_display_default_is_shared() -> None:
    assert grow() == 3
    assert grow() == 4
    assert grow([0]) == 2


def test_dataclass_field_display_defaults() -> None:
    e = Event()
    assert e.pos == (3, 4)
    assert e.scale == (-1.5, 2.5)
    assert e.label == ("go", True)
    assert Event(pos=(0, 1)).pos == (0, 1)
    assert list(e.tags) == ["a", "b"]
    assert repr(e.tags) == "('a', 'b')"
    assert len(e.none) == 0
    assert repr(e.none) == "()"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_parameter_display_defaults, test_parameter_display_defaults.__name__)
    registry.add_test_method(test_mutable_display_default_is_shared, test_mutable_display_default_is_shared.__name__)
    registry.add_test_method(test_dataclass_field_display_defaults, test_dataclass_field_display_defaults.__name__)
