# natpy-test: kind=case expect=run
# summary: Literal types of every kind, a receiver an Enum classmethod rebinds, method aliases next to other statements,
#          `super(B, self)`, `@lru_cache` options, a default an overload leaves to the implementation
# exercises: 03-semantics/type-aliases.md, 01-type-system/classes-inheritance.md §4d, 03-semantics/functions-and-calls.md §11
"""The module docstring stays first where a t-string adds an import."""
from __future__ import annotations

import typing
from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from string.templatelib import Template
from typing import Literal, overload

from test_registry import ITestRegistry

__all__ = ["Color"]


class Color(Enum):
    RED = 1
    BLUE = 2

    @classmethod
    def first(cls, /) -> Color:
        return cls.RED

    @classmethod
    def keyword(cls) -> int:
        return tripled(cls=3) + cls.BLUE.value

    @classmethod
    def parameter(cls) -> int:
        def inner(cls: int) -> int:
            return 8  # its own `cls`, not the class

        return inner(4)

    @classmethod
    def variadic(*cls: object) -> int:
        return 5


def tripled(cls: int) -> int:
    return cls * 3


def signed(x: Literal[1, -1]) -> int:
    return x


def flag(x: Literal[True, False]) -> bool:
    return x


def raw(x: Literal[b"a"]) -> bytes:
    return x


def maybe(x: typing.Literal["a", None]) -> str | None:
    return x


def nothing(x: Literal[None]) -> bool:
    return x is None


def member(x: Literal[Color.RED]) -> Color:
    return x


class Base:
    def f(self) -> int:
        return 1


class Derived(Base):
    v: int

    def __init__(self) -> None:
        self.v = 1

    def f(self) -> int:
        return super(Derived, self).f() + 1

    @property
    def x(self) -> int:
        return self.v

    @x.setter
    def x(self, n: int) -> None:
        self.v = n

    y = x
    g = h = f


@lru_cache(3, False)
def positional(x: int) -> int:
    return x + 1


@lru_cache(typed=False, maxsize=None)
def unbounded(x: int) -> int:
    return x + 2


@overload
def described(x: int = ...) -> str: ...
@overload
def described(x: str) -> str:
    pass
def described(x: int | str = 7) -> str:
    return "<" + str(x) + ">"


@dataclass(match_args=True, weakref_slot=False)
class Options:
    a: int = field(default=1, compare=False, hash=None)
    b: int = field(default=2, repr=False)


def template(x: int) -> Template:
    return t"a{x!r:>3}b{t'{x}'}"


def test_enum_receiver() -> None:
    assert Color.first() is Color.RED
    assert Color.keyword() == 11
    assert Color.parameter() == 8


def test_literal_types() -> None:
    assert signed(-1) == -1
    assert flag(True)
    assert raw(b"a") == b"a"
    assert maybe("a") == "a" and maybe(None) is None
    assert nothing(None)
    assert member(Color.RED) is Color.RED


def test_method_aliases() -> None:
    d = Derived()
    d.y = 5
    assert d.x == 5 and d.y == 5
    assert d.f() == 2 and d.g() == 2 and d.h() == 2


def test_cache_options() -> None:
    assert positional(1) == 2 and positional(1) == 2
    assert unbounded(1) == 3


def test_overload_default() -> None:
    assert described() == "<7>"
    assert described("a") == "<a>"


def test_dataclass_options() -> None:
    assert Options(1, 2) == Options(3, 2)
    assert repr(Options()) == "Options(a=1)"


def test_template() -> None:
    assert len(template(1).strings) == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_enum_receiver, test_enum_receiver.__name__)
    registry.add_test_method(test_literal_types, test_literal_types.__name__)
    registry.add_test_method(test_method_aliases, test_method_aliases.__name__)
    registry.add_test_method(test_cache_options, test_cache_options.__name__)
    registry.add_test_method(test_overload_default, test_overload_default.__name__)
    registry.add_test_method(test_dataclass_options, test_dataclass_options.__name__)
    registry.add_test_method(test_template, test_template.__name__)
