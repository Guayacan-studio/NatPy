# natpy-test: kind=error expect=error
# summary: noexcept that cannot be proven is rejected instead of terminating at run time -- an explicit
#          @__noexcept__ is trusted only for its __emit_cpp__ glue, and an override of a @__noexcept__ method
#          must be provably nothrow
# expect-error: 'first' is declared @__noexcept__ but may raise (subscript at line 18)
# expect-error: method 'area' of class 'Square' may raise (zero-division at line 43), but it overrides a noexcept method of base class 'Shape'
# expect-error: 'calls_first' is declared @__noexcept__ but may raise (calls inner_div, which may raise)
# expect-error: 'glue_at' is declared @__noexcept__ but may raise (its __emit_cpp__ glue calls `.at()`)
# expect-error: setter 'v' of class 'Strict' may raise
from __future__ import annotations

from natpy import __emit_cpp__, __noexcept__


@__noexcept__
def first(xs: list[int]) -> int:
    __emit_cpp__("/* glue is the author's promise */")
    return xs[0]


def inner_div(a: int, b: int) -> int:
    return a // b


@__noexcept__
def calls_first(a: int) -> int:
    return inner_div(a, 2) + inner_div(a, a)


class Shape:
    @__noexcept__
    def area(self) -> int:
        return 0


class Square(Shape):
    side: int

    def __init__(self, side: int) -> None:
        self.side = side

    def area(self) -> int:
        return 100 // self.side


class Circle(Shape):
    def area(self) -> int:
        return 3


@__noexcept__
def glue_at(xs: list[int]) -> int:
    return __emit_cpp__[int]("xs->_storage.at(0)")


class Loose:
    _v: int

    def __init__(self) -> None:
        self._v = 0

    @property
    def v(self) -> int:
        return self._v

    @v.setter
    @__noexcept__
    def v(self, x: int) -> None:
        self._v = x


class Strict(Loose):
    @property
    def v(self) -> int:
        return self._v

    @v.setter
    def v(self, x: int) -> None:
        self._v = 10 // x
