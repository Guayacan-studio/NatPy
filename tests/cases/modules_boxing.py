# natpy-test: kind=case expect=run
# summary: object boxing/unboxing (cast) plus the sys and types stdlib modules
# exercises: value-vs-reference.md, memory-model.md, 05-stdlib/scope-triage.md

from __future__ import annotations
from test_registry import ITestRegistry
from dataclasses import dataclass
from typing import cast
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


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_boxing, test_boxing.__name__)
    registry.add_test_method(test_sys_module, test_sys_module.__name__)
    registry.add_test_method(test_types_module, test_types_module.__name__)
