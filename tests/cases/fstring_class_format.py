# natpy-test: kind=case expect=run
# summary: f-string interpolation of a class/type object (`self.__class__`, a bare class name,
#   `type(x)`), of a plain user-class instance and of `self` inside a method (a borrowed raw
#   pointer): each formats as Python's `format(x) == str(x)`, a class by its own name.
#   Also: literal text with an embedded NUL, and pieces evaluated left to right.
# exercises: modules.md §7, classes-inheritance.md's type(x)/x.__class__ row

from __future__ import annotations
from test_registry import ITestRegistry
from typing import final


class Voiced:
    def __repr__(self) -> str:
        return "Voiced-repr"


class Plain:
    pass


@final
class Thing:
    def class_message(self) -> str:
        return f"{self.__class__} do not support adding children"

    def self_message(self) -> str:
        return f"{self} says hi"


def test_fstring_self_dot_class() -> None:
    t: Thing = Thing()
    msg: str = t.class_message()
    assert msg.startswith("<class '")
    assert "Thing" in msg
    assert msg.endswith("'> do not support adding children")


def test_fstring_bare_class_name() -> None:
    msg: str = f"{Thing}"
    assert msg.startswith("<class '")
    assert "Thing" in msg
    assert msg.endswith("'>")


def test_fstring_type_call() -> None:
    t: Thing = Thing()
    msg: str = f"{type(t)}"
    assert msg.startswith("<class '")
    assert "Thing" in msg
    assert msg.endswith("'>")


def test_fstring_instance_with_repr() -> None:
    v: Voiced = Voiced()
    assert f"{v} ok" == "Voiced-repr ok"


def test_fstring_instance_without_repr() -> None:
    p: Plain = Plain()
    msg: str = f"{p}"
    assert msg.startswith("<")
    assert "Plain" in msg
    assert "object at 0x" in msg
    assert msg.endswith(">")


def test_fstring_self_inside_method() -> None:
    v: Voiced = Voiced()
    assert v.__repr__() != ""
    t: Thing = Thing()
    msg: str = t.self_message()
    assert msg.startswith("<")
    assert "Thing" in msg
    assert msg.endswith(" says hi")


def _logged(log: list[str], piece: str) -> str:
    log.append(piece)
    return piece


def test_fstring_pieces() -> None:
    n = 7
    s = f"a\0b{n}c"
    assert len(s) == 5
    assert s == "a\0b7c"
    log: list[str] = []
    joined = f"{_logged(log, 'x')}-{_logged(log, 'y')}-{_logged(log, 'z')}"
    assert joined == "x-y-z"
    assert log == ["x", "y", "z"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_fstring_self_dot_class, test_fstring_self_dot_class.__name__)
    registry.add_test_method(test_fstring_bare_class_name, test_fstring_bare_class_name.__name__)
    registry.add_test_method(test_fstring_type_call, test_fstring_type_call.__name__)
    registry.add_test_method(test_fstring_instance_with_repr, test_fstring_instance_with_repr.__name__)
    registry.add_test_method(test_fstring_instance_without_repr, test_fstring_instance_without_repr.__name__)
    registry.add_test_method(test_fstring_self_inside_method, test_fstring_self_inside_method.__name__)
    registry.add_test_method(test_fstring_pieces, test_fstring_pieces.__name__)
