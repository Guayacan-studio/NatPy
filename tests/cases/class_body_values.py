# natpy-test: kind=case expect=run
# summary: a class-body value is evaluated once, when the class body runs -- every instance starts from it (a mutable one is shared, a hand-written __init__ need not assign it) and the class reads it as `C.x`; a `ClassVar[T]` is one value for the class, its subclasses and every instance, assigned through its class
# exercises: classes-inheritance.md §4b, §4c

from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from test_registry import ITestRegistry

_cb_trace: list[str] = []


def _cb_make(tag: str) -> list[int]:
    _cb_trace.append(tag)
    return []


class CbPlain:
    x: int = 5
    name: str = "p"
    items: list[int] = _cb_make("CbPlain.items")
    marker: object = object()

    def __init__(self, flag: bool) -> None:
        if flag:
            self.x = 9


class CbSub(CbPlain):
    pass


class CbNoInit:
    tags: list[str] = []
    n: int = 1


class CbCounter:
    created: ClassVar[int] = 0
    registry: ClassVar[list[str]] = []
    label: str

    def __init__(self, label: str) -> None:
        CbCounter.created += 1
        CbCounter.registry.append(label)
        self.label = label

    def seen(self) -> int:
        return self.created + len(self.registry)

    @classmethod
    def total(cls) -> int:
        return cls.created


class CbCounterChild(CbCounter):
    pass


class CbPool:
    items: ClassVar[list[int]] = [1]

    @staticmethod
    def reset() -> int:
        CbPool.items = [9]
        return 5


@dataclass
class CbData:
    x: int
    unit: ClassVar[str] = "cm"
    scale: float = 1.5
    extra: list[int] = field(default_factory=list)

    def show(self) -> str:
        return str(self.x) + self.unit


def test_class_body_values_initialize_instances() -> None:
    assert _cb_trace == ["CbPlain.items"]
    a = CbPlain(False)
    b = CbPlain(True)
    c = CbSub(False)
    a.items.append(1)
    assert (a.x, b.x, c.x, a.name) == (5, 9, 5, "p")
    assert b.items == [1] and c.items is a.items and a.marker is c.marker
    assert CbPlain.x == 5 and CbSub.name == "p" and CbPlain.items is a.items
    r1 = CbNoInit()
    r2 = CbNoInit()
    r1.tags.append("t")
    r1.n = 4
    assert r2.tags == ["t"] and r2.n == 1 and r1.n == 4 and CbNoInit.n == 1
    assert _cb_trace == ["CbPlain.items"]


def test_class_variables_are_shared() -> None:
    assert CbCounter.created == 0
    first = CbCounter("a")
    second = CbCounterChild("b")
    assert CbCounter.created == 2 and CbCounterChild.created == 2
    assert first.created == 2 and second.registry == ["a", "b"]
    assert first.seen() == 4 and CbCounter.total() == 2 and CbCounterChild.total() == 2
    CbCounter.created = 10
    assert second.created == 10
    # The call replaces the very class variable it is appended to: the old list is held until the append ran
    # (store-effects.md), so the 5 lands in it, not in freed storage.
    old = CbPool.items
    CbPool.items.append(CbPool.reset())
    assert old == [1, 5] and CbPool.items == [9]


def test_dataclass_class_variable_is_no_field() -> None:
    d = CbData(3)
    assert d.show() == "3cm" and d.scale == 1.5 and CbData.scale == 1.5 and d.extra == []
    CbData.unit = "mm"
    assert CbData(4).show() == "4mm" and d.unit == "mm"
    assert CbData(4) == CbData(4, 1.5, [])


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_class_body_values_initialize_instances,
                             test_class_body_values_initialize_instances.__name__)
    registry.add_test_method(test_class_variables_are_shared, test_class_variables_are_shared.__name__)
    registry.add_test_method(test_dataclass_class_variable_is_no_field, test_dataclass_class_variable_is_no_field.__name__)
