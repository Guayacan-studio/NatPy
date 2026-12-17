# natpy-test: kind=case expect=run
# summary: the shapes definite field initialization (classes-inheritance.md §4a) must ACCEPT --
#   the complement of tests/errors/err_field_not_definitely_assigned.py. A field assigned in
#   every arm of a branch, one assigned through a pass-through `@property` setter, a `T | None`
#   and an `int` field left for their empty states, a `Callable` and a `@value_type` field both
#   assigned, and a `self.<field>` read (which is not an escape -- it cannot run any code).
# exercises: 01-type-system/classes-inheritance.md §4a
from __future__ import annotations
from dataclasses import dataclass
from typing import Callable, final

from natpy import value_type
from test_registry import ITestRegistry


@value_type
@final
@dataclass(frozen=True)
class Point:
    x: int
    y: int


def double(n: int) -> int:
    return n * 2


class Configured:
    # No default and a sentinel empty state: each must be assigned on every path.
    name: str
    op: Callable[[int], int]
    origin: Point
    # Empty states that are real values of their own type, so the pass never
    # requires them -- this class compiling at all is that assertion. They are
    # deliberately never READ: CPython would raise AttributeError where NatPy
    # reads the empty state, a documented deviation an oracle-differential
    # fixture cannot assert either way (§4a).
    count: int
    note: str | None

    _label: str

    def __init__(self, flag: bool) -> None:
        if flag:
            self.name = "yes"
        else:
            self.name = "no"
        # Reading a field already assigned is an ordinary load, not an escape.
        self.op = double
        self.origin = Point(len(self.name), 2)
        self.label = self.name + "!"

    @property
    def label(self) -> str:
        return self._label

    @label.setter
    def label(self, value: str) -> None:
        self._label = value


def test_every_path_assigns() -> None:
    yes: Configured = Configured(True)
    assert yes.name == "yes"
    assert yes.op(21) == 42
    assert yes.origin.x == 3
    assert yes.origin.y == 2
    assert yes.label == "yes!"

    no: Configured = Configured(False)
    assert no.name == "no"
    assert no.label == "no!"
    assert no.origin.x == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_every_path_assigns, test_every_path_assigns.__name__)
