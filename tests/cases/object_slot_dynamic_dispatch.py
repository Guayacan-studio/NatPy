# natpy-test: kind=case expect=run
# summary: `repr`/`str`/`format`/`==`/`type()` of values held in `object` slots reach the runtime class's own
#   behavior -- a user class with dunders, a class object (`==` item by item inside an object tuple, `str`/`repr`/`format`), an
#   exception subclass with its own `message` field, and a boxed int
# exercises: 01-type-system/runtime-type-info.md (NatpyDynOps)
from __future__ import annotations

from test_registry import ITestRegistry


class Shown:
    def __repr__(self) -> str:
        return "Shown!"


class Plain:
    pass


class AppError(Exception):
    message: str

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message + "?"


def test_user_class_in_object_slot() -> None:
    o: object = Shown()
    assert repr(o) == "Shown!"
    assert str(o) == "Shown!"
    assert f"{o}" == "Shown!"
    p: object = Plain()
    assert p == p
    assert type(p) is Plain


def test_class_object_in_object_slot() -> None:
    a: tuple[object, ...] = (Plain, 1)
    b: tuple[object, ...] = (Plain, 1)
    assert a == b
    c: object = Plain
    assert str(c) == str(Plain)
    assert repr(c) == repr(Plain)
    assert f"{c}" == str(Plain)


def test_exception_and_box_in_object_slot() -> None:
    e: object = AppError("boom")
    assert str(e) == "boom"
    assert repr(e) == "AppError('boom')"
    n: object = 42
    assert repr(n) == "42"
    assert f"{n}" == "42"
    m: object = 42
    assert n == m


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_user_class_in_object_slot, test_user_class_in_object_slot.__name__)
    registry.add_test_method(test_class_object_in_object_slot, test_class_object_in_object_slot.__name__)
    registry.add_test_method(test_exception_and_box_in_object_slot, test_exception_and_box_in_object_slot.__name__)
