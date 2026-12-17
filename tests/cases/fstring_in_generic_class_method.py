# natpy-test: kind=case expect=run
# summary: an f-string inside a generic class's method (emitted inline in the module header, not the .cpp) compiles
#   on both backends -- including an enum-typed field and a type-parameter-typed value as replacement fields
# exercises: 02-runtime-library/strings.md, 01-type-system/generics.md
from __future__ import annotations

from enum import Enum

from test_registry import ITestRegistry


class Mode(Enum):
    ONCE = 0
    LOOP = 1


class Keyframes[T]:
    _mode: Mode
    _value: T

    def __init__(self, mode: Mode, value: T) -> None:
        self._mode = mode
        self._value = value

    def describe(self) -> str:
        return f"mode={self._mode} value={self._value}"

    def check(self) -> None:
        if self._mode != Mode.ONCE:
            raise ValueError(f"Unknown mode: {self._mode}")


def test_fstring_in_generic_method() -> None:
    assert Keyframes[int](Mode.ONCE, 3).describe() == "mode=Mode.ONCE value=3"
    assert Keyframes[str](Mode.LOOP, "x").describe() == "mode=Mode.LOOP value=x"


def test_fstring_raise_in_generic_method() -> None:
    Keyframes[float](Mode.ONCE, 1.5).check()
    try:
        Keyframes[float](Mode.LOOP, 1.5).check()
        assert False
    except ValueError as e:
        assert str(e) == "Unknown mode: Mode.LOOP"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_fstring_in_generic_method, test_fstring_in_generic_method.__name__)
    registry.add_test_method(test_fstring_raise_in_generic_method, test_fstring_raise_in_generic_method.__name__)
