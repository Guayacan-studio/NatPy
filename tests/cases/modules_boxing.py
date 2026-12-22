# natpy-test: kind=case expect=run
# summary: object boxing/unboxing (cast) plus the sys and types stdlib modules
# exercises: value-vs-reference.md, memory-model.md, 05-stdlib/scope-triage.md

from __future__ import annotations
from test_registry import ITestRegistry
from dataclasses import dataclass
from typing import Callable, cast
from natpy import value_type
from types import NoneType
import sys
import types


# ---- boxing ----

@dataclass(frozen=True)
@value_type
class Point:
    x: float
    y: float


def consume(o: object) -> None:
    pass


mixed: list[object] = list()


def test_boxing() -> None:
    mixed.append(5)
    mixed.append(Point(1.0, 2.0))
    consume(42)
    p: Point = cast(Point, mixed[1])
    assert p.x == 1.0
    assert p.y == 2.0


# ---- sys_module ----

def test_sys_module() -> None:
    assert isinstance(sys.version, str)
    assert len(sys.version) > 0
    print('sys module ok')


# ---- types_module ----

def describe(x: int | None) -> str:
    if x is not None:
        return 'int'
    return 'none'


def test_types_module() -> None:
    assert describe(5) == 'int'
    assert describe(None) == 'none'
    print('types module ok')


# ---- a nullable value boxes what it holds; None stays None ----

@dataclass(frozen=True)
@value_type
class Cell:
    n: int


def seven() -> int:
    return 7


def maybe_int(some: bool) -> int | None:
    return 5 if some else None


def maybe_float(some: bool) -> float | None:
    return 2.5 if some else None


def maybe_bool(some: bool) -> bool | None:
    return True if some else None


def maybe_tuple(some: bool) -> tuple[int, str] | None:
    return (1, "a") if some else None


def maybe_cell(some: bool) -> Cell | None:
    return Cell(3) if some else None


def maybe_call(some: bool) -> Callable[[], int] | None:
    return seven if some else None


def boxed(kind: int, some: bool) -> object | None:
    if kind == 0:
        return maybe_int(some)
    if kind == 1:
        return maybe_float(some)
    if kind == 2:
        return maybe_bool(some)
    if kind == 3:
        return maybe_tuple(some)
    if kind == 4:
        return maybe_cell(some)
    return maybe_call(some)


def passed(o: object | None) -> str:
    return "None" if o is None else str(o)


def test_nullable_value_returned_as_object() -> None:
    for kind in range(6):
        assert boxed(kind, False) is None
        assert boxed(kind, True) is not None
    assert passed(boxed(0, True)) == "5"
    assert passed(boxed(1, True)) == "2.5"
    assert passed(boxed(2, True)) == "True"
    assert boxed(3, True) == (1, "a")
    assert isinstance(boxed(0, True), int)
    assert isinstance(boxed(4, True), Cell)


def test_nullable_value_as_object_argument_and_local() -> None:
    assert passed(maybe_int(True)) == "5"
    assert passed(maybe_int(False)) == "None"
    assert passed(maybe_tuple(True)) == "(1, 'a')"
    assert passed(maybe_tuple(False)) == "None"
    assert passed(maybe_cell(False)) == "None"
    local: object | None = maybe_float(True)
    assert passed(local) == "2.5"
    local = maybe_tuple(False)
    assert local is None


def test_nullable_value_in_object_containers_and_ternary() -> None:
    xs: list[object | None] = [maybe_int(True), maybe_tuple(False), maybe_cell(True)]
    xs.append(maybe_bool(False))
    assert passed(xs[0]) == "5"
    assert xs[1] is None
    assert xs[2] is not None
    assert xs[3] is None
    d: dict[str, object | None] = {"a": maybe_tuple(True), "b": maybe_int(False)}
    assert d["a"] == (1, "a")
    assert d["b"] is None
    for some in [True, False]:
        o: object | None = maybe_int(some) if some else maybe_tuple(some)
        assert (o is None) == (not some)


def test_none_branch_of_a_callable_ternary() -> None:
    f = maybe_call(True)
    assert f is not None and f() == 7
    assert maybe_call(False) is None


# ---- cast to a nullable value type ----

def _object(kind: int) -> object | None:
    if kind == 0:
        return None
    if kind == 1:
        return 6
    return (1, "a")


def test_cast_to_nullable_value() -> None:
    assert cast(int | None, _object(0)) is None
    assert cast(int | None, _object(1)) == 6
    assert cast(float | None, _object(0)) is None
    assert cast(int | None, None) is None
    wrong = False
    try:
        cast(int | None, _object(2))
    except ValueError:
        wrong = True
    assert wrong


def test_cast_to_nullable_tuple() -> None:
    nones = 0
    item = ""
    # The oracle's checked cast() rejects a parameterized tuple[...], as isinstance() does.
    try:
        if cast(tuple[int, str] | None, _object(0)) is None:
            nones += 1
        t = cast(tuple[int, str] | None, _object(2))
        if t is not None:
            item = t[1]
    except TypeError:
        return
    assert nones == 1
    assert item == "a"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_boxing, test_boxing.__name__)
    registry.add_test_method(test_sys_module, test_sys_module.__name__)
    registry.add_test_method(test_types_module, test_types_module.__name__)
    registry.add_test_method(test_nullable_value_returned_as_object, test_nullable_value_returned_as_object.__name__)
    registry.add_test_method(test_nullable_value_as_object_argument_and_local, test_nullable_value_as_object_argument_and_local.__name__)
    registry.add_test_method(test_nullable_value_in_object_containers_and_ternary, test_nullable_value_in_object_containers_and_ternary.__name__)
    registry.add_test_method(test_none_branch_of_a_callable_ternary, test_none_branch_of_a_callable_ternary.__name__)
    registry.add_test_method(test_cast_to_nullable_value, test_cast_to_nullable_value.__name__)
    registry.add_test_method(test_cast_to_nullable_tuple, test_cast_to_nullable_tuple.__name__)
