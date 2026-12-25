# natpy-test: kind=error expect=error
# summary: a base is a class, and a value type inherits from value types and overrides nothing of any ancestor
# expect-error: class 'NoClass1' cannot inherit from 'int', which is not a class
# expect-error: class 'NoClass2' cannot inherit from 'float', which is not a class
# expect-error: class 'NoClass3' cannot inherit from 'cython.int', which is not a class
# expect-error: class 'NoClass4' cannot inherit from 'tuple[int, int]', which is not a class
# expect-error: class 'NoClass5' cannot inherit from 'Callable[[int], int]', which is not a class
# expect-error: class 'NoClass6' cannot inherit from 'type[Plain]', which is not a class
# expect-error: class 'NoClass7' cannot inherit from 'Plain | None', which is not a class
# expect-error: class 'NoClass8' cannot inherit from 'None', which is not a class
# expect-error: value type 'Dot' cannot inherit from non-value-type base 'Drawn'
# expect-error: value type 'Rooty' cannot inherit from non-value-type base 'ABC'
# expect-error: class 'Marked' inherits from 'Flag', which NatPy does not support
# expect-error: value type 'Shaped' cannot inherit from non-value-type base 'Norm'
# expect-error: value type 'Closer' overrides method 'norm' defined by its value-type base 'Point'
# expect-error: value type 'OfBox' cannot inherit from non-value-type base 'Box[int]'
# expect-error: class 'Tuple2' cannot inherit from 'tuple', which is marked @final
# expect-error: class 'Ordered' cannot inherit from 'OrderedDict', which is marked @final
from __future__ import annotations

import cython
import enum
from abc import ABC, abstractmethod
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable, Protocol

from natpy import value_type


class Plain:
    pass


class Norm(Protocol):
    def norm(self) -> int: ...


class NoClass1(int):
    pass


class NoClass2(float):
    pass


class NoClass3(cython.int):
    pass


class NoClass4(tuple[int, int]):
    pass


class NoClass5(Callable[[int], int]):
    pass


class NoClass6(type[Plain]):
    pass


class NoClass7(Plain | None):
    pass


class NoClass8(None):
    pass


class Box[T]:
    pass


@value_type
@dataclass
class Point:
    x: int

    def norm(self) -> int:
        return self.x


@value_type
@dataclass
class Near(Point):
    y: int


@value_type
@dataclass
class Far(Near):
    z: int


@value_type
@dataclass
class Closer(Point):
    z: int

    def norm(self) -> int:
        return self.z


@value_type
@dataclass
class OfBox(Box[int]):
    x: int


class Tuple2(tuple[int, ...]):
    pass


class Ordered(OrderedDict[int, int]):
    pass


@value_type
@dataclass
class Rooted(object):
    x: int


@value_type
@dataclass
class Rooty(ABC):
    x: int


class Drawn(ABC):
    @abstractmethod
    def draw(self) -> int: ...


@value_type
@dataclass
class Dot(Drawn):
    x: int

    def draw(self) -> int:
        return self.x


@value_type
@dataclass
class Shaped(Norm):
    x: int

    def norm(self) -> int:
        return self.x


class Marked(enum.Flag):
    A = 1


class Reads(Point):
    @staticmethod
    def norm() -> int:
        return 1


def __main__() -> int:
    return 0
