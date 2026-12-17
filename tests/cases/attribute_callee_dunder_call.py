# natpy-test: kind=case expect=run
# summary: obj.attr(args) dispatches __call__ when attr is a property or field holding a callable object
# exercises: functions-and-calls.md, generics.md, properties.md

from __future__ import annotations
from test_registry import ITestRegistry


class AttrCall__Adder:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def __call__(self, x: int) -> int:
        return self.base + x


class AttrCall__Event[T]:
    total: int

    def __init__(self) -> None:
        self.total = 0

    def __call__(self, item: T) -> None:
        self.total += 1


class AttrCall__Owner:
    plain: AttrCall__Adder
    _adder: AttrCall__Adder

    def __init__(self) -> None:
        self.plain = AttrCall__Adder(100)
        self._adder = AttrCall__Adder(10)

    @property
    def adder(self) -> AttrCall__Adder:
        return self._adder


class AttrCall__Box[T]:
    _changed: AttrCall__Event[T]
    items: list[T]

    def __init__(self) -> None:
        self._changed = AttrCall__Event[T]()
        self.items = []

    @property
    def changed(self) -> AttrCall__Event[T]:
        return self._changed

    def add(self, item: T) -> None:
        self.items.append(item)
        self.changed(item)


def test_attribute_callee_dunder_call() -> None:
    owner = AttrCall__Owner()
    assert owner.adder(5) == 15
    assert owner.plain(5) == 105
    assert owner.adder(1) + owner.plain(2) == 113

    box = AttrCall__Box[str]()
    box.add("a")
    box.add("b")
    assert box.changed.total == 2
    assert len(box.items) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_attribute_callee_dunder_call, test_attribute_callee_dunder_call.__name__)
