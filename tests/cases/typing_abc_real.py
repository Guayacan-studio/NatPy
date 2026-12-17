# natpy-test: kind=case expect=run
# summary: `typing` and `abc` as real modules -- `from abc import ABC` gives
#   a real (empty) base class; `from typing import Sequence/Iterable/Mapping`
#   resolves to the same real `builtins` collection ABCs it re-exports, so
#   isinstance / iteration / annotations behave identically to CPython;
#   `Any` resolves (erased to object); `Optional[X]` is `X | None`;
#   `class X[T](Generic[T])` compiles with `Generic` as a no-op base.
# exercises: 03-semantics/modules.md §1a, 05-stdlib/scope-triage.md,
#   01-type-system/generics.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Any, Iterable, Mapping, Optional, Sequence
from abc import ABC, abstractmethod


# ---- abc_real: ABC is a real, empty base class ----

class typing_abc_real__Shape(ABC):
    @abstractmethod
    def area(self) -> int: ...


class typing_abc_real__Square(typing_abc_real__Shape):
    side: int

    def __init__(self, side: int) -> None:
        self.side = side

    def area(self) -> int:
        return self.side * self.side


class typing_abc_real__Circle(typing_abc_real__Shape):
    r: int

    def __init__(self, r: int) -> None:
        self.r = r

    def area(self) -> int:
        return 3 * self.r * self.r


def typing_abc_real__total(shapes: Sequence[typing_abc_real__Shape]) -> int:
    acc: int = 0
    for s in shapes:
        acc += s.area()
    return acc


def test_abc_real_base_and_dispatch() -> None:
    sq: typing_abc_real__Square = typing_abc_real__Square(3)
    ci: typing_abc_real__Circle = typing_abc_real__Circle(2)
    assert sq.area() == 9
    assert ci.area() == 12
    assert isinstance(sq, typing_abc_real__Shape)
    assert isinstance(ci, typing_abc_real__Shape)
    assert not isinstance(sq, typing_abc_real__Circle)
    shapes: list[typing_abc_real__Shape] = [sq, ci, typing_abc_real__Square(1)]
    assert typing_abc_real__total(shapes) == 22


# ---- typing_real: collection ABCs from `typing` are the builtins ones ----

def typing_abc_real__first(xs: Iterable[int], fallback: int) -> int:
    for v in xs:
        return v
    return fallback


def typing_abc_real__lookup(m: Mapping[str, int], key: str) -> Optional[int]:
    if key in m:
        return m[key]
    return None


def test_typing_collection_abcs() -> None:
    nums: list[int] = [10, 20, 30]
    nums_seq: Sequence[int] = nums
    assert len(nums_seq) == 3
    assert nums_seq[0] == 10
    assert typing_abc_real__first(nums, -1) == 10
    empty: list[int] = []
    assert typing_abc_real__first(empty, -1) == -1

    table: dict[str, int] = {"a": 1, "b": 2}
    table_map: Mapping[str, int] = table
    got: Optional[int] = typing_abc_real__lookup(table_map, "b")
    assert got is not None
    assert got == 2
    assert typing_abc_real__lookup(table_map, "z") is None


# ---- any_marker: `Any` resolves (erased to object) ----
# Before `typing` became a real module, `from typing import Any` + `x: Any`
# was an "unresolved type name" compile error. Now `Any` resolves (to
# `object`), so it is usable in every annotation position.

typing_abc_real__anything: Any = "payload"


def typing_abc_real__identity(v: Any) -> Any:
    return v


def test_any_resolves() -> None:
    r: Any = typing_abc_real__identity(typing_abc_real__anything)
    assert r is typing_abc_real__anything
    s: str = "x"
    boxed: Any = s
    assert boxed is s


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_abc_real_base_and_dispatch, test_abc_real_base_and_dispatch.__name__)
    registry.add_test_method(test_typing_collection_abcs, test_typing_collection_abcs.__name__)
    registry.add_test_method(test_any_resolves, test_any_resolves.__name__)
