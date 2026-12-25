# Arguments of every kind against generic parameters: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from collections.abc import Iterator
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


def gen(n: int) -> Iterator[int]:
    yield n


def bounded_t[T: C](a: T) -> list[T]:
    return []


def beside_type_t[T](a: T, b: type[T]) -> T:
    return a


def bounded_type_t[T: C](a: type[T]) -> list[T]:
    return []


def generic_all_t_none[T](*a: T | None) -> list[T]:
    return []


def case_generic_all_t_none_none() -> None:
    y = generic_all_t_none(None)


def case_bounded_type_t_int() -> None:
    y = bounded_type_t(int)  # ERR type argument 'int' does not satisfy the bound 'C' of type parameter 'T' of 'bounded_type_t'


def case_bounded_t_list() -> None:
    y = bounded_t(list())  # ERR type argument 'list[object]' does not satisfy the bound 'C' of type parameter 'T' of 'bounded_t'


def case_bounded_type_t_gen_1() -> None:
    y = bounded_type_t(gen(1))  # ERR incompatible type: a generator of 'int' is not assignable to 'type[T]' (a generator is only an Iterable)


def case_beside_type_t_1_gen_1() -> None:
    y = beside_type_t(1, gen(1))  # ERR incompatible type: a generator of 'int' is not assignable to 'type[int]' (a generator is only an Iterable)


def __main__() -> int:
    return 0
