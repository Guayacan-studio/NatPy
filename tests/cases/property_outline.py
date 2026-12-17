# natpy-test: kind=case expect=run
# summary: @property S2 outline synthesis reaches S6 emission and executes correctly (Phase B, plan-properties.md)
# exercises: classes-inheritance.md, plan-properties.md
from __future__ import annotations
from test_registry import ITestRegistry


class MyClass:
    _age: int

    def __init__(self) -> None:
        self._age = 0

    @property
    def age(self) -> int:
        return self._age

    @age.setter
    def age(self, value: int) -> None:
        self._age = value


def test_property_outline() -> None:
    m: MyClass = MyClass()
    assert m.age == 0
    m.age = 42
    assert m.age == 42


class property_ctor_via_setter__Widget:
    _prefix: str

    def __init__(self, prefix: str = '') -> None:
        # A required (non-nullable) field assigned indirectly, through its own
        # property setter, must still satisfy the constructor's member-init-
        # list requirement -- the setter here does nothing but assign straight
        # through to `_prefix`, so this is exactly as sound as `self._prefix =
        # prefix` directly.
        self.prefix = prefix

    @property
    def prefix(self) -> str:
        return self._prefix

    @prefix.setter
    def prefix(self, value: str) -> None:
        self._prefix = value


def test_property_ctor_via_setter() -> None:
    w = property_ctor_via_setter__Widget('hi')
    assert w.prefix == 'hi'
    w.prefix = 'bye'
    assert w.prefix == 'bye'


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_property_outline, test_property_outline.__name__)
    registry.add_test_method(test_property_ctor_via_setter, test_property_ctor_via_setter.__name__)
