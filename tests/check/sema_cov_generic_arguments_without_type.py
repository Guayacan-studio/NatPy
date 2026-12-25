# Arguments that leave a type parameter without a type: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from typing import ClassVar


class C:
    kind: ClassVar[int] = 1
    x: int
    items: list[int]

    def __init__(self, x: int = 0) -> None:
        self.x = x
        self.items: list[int] = []

    def m(self, a: int = 1) -> int:
        return self.x + a

    @property
    def p(self) -> int:
        return self.x

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


def ident[T](a: T) -> T:
    return a


def bounded_type_t[T: C](a: type[T]) -> list[T]:
    return []


def generic_named_t_none[T](**a: T | None) -> list[T]:
    return []


def case_bounded_type_t_ident() -> None:
    y = bounded_type_t(ident)  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its empty display a type


def case_generic_named_t_none_z_none() -> None:
    y = generic_named_t_none(z=None)  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its empty display a type


def __main__() -> int:
    return 0
