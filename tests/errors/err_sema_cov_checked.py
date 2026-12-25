# natpy-test: kind=error expect=error
# summary: defaults, constants and overrides whose signatures resolve but whose values or bodies do not fit them
# expect-error: incompatible type: 'Shade' is not assignable to 'Color'
# expect-error: a function or lambda has no type of its own to be an 'object': give it to a 'Callable'-annotated variable first
# expect-error: 'function' object has no attribute 'missing'
# expect-error: name 'missing' is not defined
# expect-error: incompatible type: 'str' is not assignable to 'int'
# expect-error: 'OwnOfBoth.f' overrides 'Overloaded.f', and an overloaded method may only override one whose overload set is identical, signature for signature
from __future__ import annotations

from abc import ABC
from copy import deepcopy
from dataclasses import replace
from enum import Enum
from typing import Final, overload


class Color(Enum):
    RED = 1


class Shade(Enum):
    RED = 1


def member_of_another(x: Color = Shade.RED) -> int:
    return 1


def intrinsic(x: object = deepcopy) -> int:
    return 1


def attribute_of_intrinsic(x: object = replace.missing) -> int:
    return 1


def undefined(x: int = missing) -> int:
    return x


def undefined_attribute(x: int = missing.y) -> int:
    return x


class Constants:
    text: Final[int] = "s"
    nothing: Final[int] = None


class Overloaded(ABC):
    @overload
    def f(self, a: int) -> int: ...
    @overload
    def f(self, a: str) -> int: ...
    def f(self, a: int | str) -> int:
        return 1


class Plain(ABC):
    def f(self, a: int) -> int:
        return 2


class OwnOfBoth(Overloaded, Plain):
    def f(self, a: int) -> int:
        return 3


def __main__() -> int:
    return 0
