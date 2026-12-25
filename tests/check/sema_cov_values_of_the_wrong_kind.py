# A function, a tuple or a class where a slot, a bound or a store takes something else.
from __future__ import annotations

from collections.abc import Callable
from typing import Protocol


class Settable(Protocol):
    @property
    def v(self) -> int: ...

    @v.setter
    def v(self, x: int) -> None: ...


class ReadOnly:
    @property
    def v(self) -> int:
        return 1


class Sized2(Protocol):
    def __len__(self) -> int: ...


def fn(a: int) -> int:
    return a


def set_v[T: Settable](x: T) -> None:
    x.v = 2


def take_sized[T: Sized2](x: T) -> None:
    pass


def listed[T](x: T) -> list[T]:
    return [x]


def a_tuple_has_a_length() -> None:
    take_sized((1, 2))


def a_function_in_a_none_slot() -> None:
    a: None = fn  # ERR is not assignable to 'None'


def a_getter_alone_is_not_settable() -> None:
    set_v(ReadOnly())  # ERR its 'v' is a property, where the Protocol declares a setter for it


def a_pair_is_no_triple() -> None:
    y: list[tuple[int, int, int]] = listed((1, 2))  # ERR 'tuple[int, int, int]'


def super_outside_a_class() -> None:
    super().x = 1  # ERR 'super().x' cannot be assigned: write 'self.x = ...'


def a_callable_in_a_type_slot(g: Callable[[], int]) -> None:
    a: type = g  # ERR incompatible type: 'Callable[[], int]' is not assignable to 'type'


def a_tuple_in_a_type_slot(t: tuple[int, int]) -> None:
    a: type = t  # ERR incompatible type: 'tuple[int, int]' is not assignable to 'type'


def __main__() -> int:
    return 0
