# Fields that `__init__` leaves unset: each line's diagnostics.
from __future__ import annotations

from dataclasses import dataclass


class Box[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []


# The default of a generic dataclass's field is what its synthesized `__init__` passes, and this one is written by hand.
@dataclass
class Generic[T]:
    box: Box[T] = Box()

    def __init__(self) -> None:
        pass  # ERR field 'box' of class 'Generic' is not assigned on every path through '__init__'


def parse(text: str) -> Box[int]:
    raise ValueError(text)


# What a handler may find unset: the store comes after what raises.
class Swallows:
    value: Box[int]
    other: Box[int]
    first: Box[int]

    def __init__(self, text: str, d: dict[str, Box[int]]) -> None:
        self.first = Box()  # ERR field 'value' of class 'Swallows' is not assigned on every path  # ERR field 'other' of class 'Swallows' is not assigned on every path
        try:
            self.value = parse(text)
            self.other = Box()
        except ValueError:
            pass


class Looks:
    value: Box[int]

    def __init__(self, d: dict[str, Box[int]]) -> None:
        try:  # ERR field 'value' of class 'Looks' is not assigned on every path
            self.value = d["a"]
        except KeyError:
            print("none")


class Quiet:
    def __enter__(self) -> None:
        pass

    def __exit__(self, kind: object, error: object, trace: object) -> bool:
        return True


class Suppresses:
    value: Box[int]

    def __init__(self, text: str) -> None:
        with Quiet():  # ERR field 'value' of class 'Suppresses' is not assigned on every path
            self.value = parse(text)


class ReadsInHandler:
    value: Box[int]

    def __init__(self, text: str) -> None:
        try:
            self.value = parse(text)
        except ValueError:
            print(self.value.items)  # ERR field 'value' of class 'ReadsInHandler' is read before '__init__' assigns it
            raise


def __main__() -> int:
    return 0
