# natpy-test: kind=error expect=error
# summary: only a parameter that holds None defaults to it, a number and a value type included
# expect-error: parameter 'p0' has type 'int', which does not hold None, and cannot default to None; write 'int | None = None' instead
# expect-error: parameter 'p1' has type 'float', which does not hold None, and cannot default to None; write 'float | None = None' instead
# expect-error: parameter 'p2' has type 'bool', which does not hold None, and cannot default to None; write 'bool | None = None' instead
# expect-error: parameter 'p3' has type 'Point', which does not hold None, and cannot default to None; write 'Point | None = None' instead
# expect-error: parameter 'p4' has type 'Color', which does not hold None, and cannot default to None; write 'Color | None = None' instead
# expect-error: parameter 'p5' has type 'cython.int', which does not hold None, and cannot default to None; write 'cython.int | None = None' instead
# expect-error: parameter 'p6' has type 'list[int]', which does not hold None, and cannot default to None; write 'list[int] | None = None' instead
# expect-error: parameter 'p7' has type 'Callable[[int], int]', which does not hold None, and cannot default to None; write 'Callable[[int], int] | None = None' instead
# expect-error: parameter 'q' has type 'int'
# expect-error: parameter 'r' has type 'float'
from __future__ import annotations

import cython
from dataclasses import dataclass
from enum import Enum
from typing import Callable

from natpy import value_type


class Color(Enum):
    RED = 1


@value_type
@dataclass
class Point:
    x: int


def f0(p0: int = None) -> None:
    pass


def f1(p1: float = None) -> None:
    pass


def f2(p2: bool = None) -> None:
    pass


def f3(p3: Point = None) -> None:
    pass


def f4(p4: Color = None) -> None:
    pass


def f5(p5: cython.int = None) -> None:
    pass


def f6(p6: list[int] = None) -> None:
    pass


def f7(p7: Callable[[int], int] = None) -> None:
    pass


class K:
    def m(self, q: int = None) -> None:
        pass

    @staticmethod
    def s(r: float = None) -> None:
        pass

    def fine(self, a: int | None = None, b: None = None) -> None:
        pass


def __main__() -> int:
    return 0
