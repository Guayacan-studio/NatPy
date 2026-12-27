# Fields that `__init__` leaves unset: each line's diagnostics.
from __future__ import annotations

from collections.abc import Iterator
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


class Checked:
    ok: bool

    def __init__(self, ok: bool) -> None:
        self.ok = ok

    def __bool__(self) -> bool:
        if not self.ok:
            raise ValueError("no")
        return True

    def __hash__(self) -> int:
        raise ValueError("no")


class UnsetByTruth:
    value: Checked

    def __init__(self, c: Checked) -> None:
        try:  # ERR field 'value' of class 'UnsetByTruth' is not assigned on every path
            if c:
                pass
            self.value = c
        except ValueError:
            pass


class UnsetByNot:
    value: Checked

    def __init__(self, c: Checked) -> None:
        try:  # ERR field 'value' of class 'UnsetByNot' is not assigned on every path
            b = not c
            self.value = c
        except ValueError:
            pass


class UnsetByHash:
    value: Checked

    def __init__(self, c: Checked) -> None:
        try:  # ERR field 'value' of class 'UnsetByHash' is not assigned on every path
            d = {c: 1}
            self.value = c
        except ValueError:
            pass


class UnsetBySpread:
    value: Checked

    def __init__(self, c: Checked, items: Iterator[int]) -> None:
        try:  # ERR field 'value' of class 'UnsetBySpread' is not assigned on every path
            xs = [*items]
            self.value = c
        except ValueError:
            pass


class UnsetByUnpacking:
    value: Checked

    def __init__(self, c: Checked, items: list[int]) -> None:
        try:  # ERR field 'value' of class 'UnsetByUnpacking' is not assigned on every path
            a, b = items
            self.value = c
        except ValueError:
            pass


class UnsetByDivision:
    value: Checked

    def __init__(self, c: Checked, n: int) -> None:
        try:  # ERR field 'value' of class 'UnsetByDivision' is not assigned on every path
            m = 1 // n
            self.value = c
        except ZeroDivisionError:
            pass


class UnsetByComparison:
    value: Checked

    def __init__(self, c: Checked, d: list[Checked]) -> None:
        try:  # ERR field 'value' of class 'UnsetByComparison' is not assigned on every path
            same = [c] == d
            self.value = c
        except ValueError:
            pass


class SetBeforeAnythingRaises:
    value: Checked

    def __init__(self, c: Checked, n: int, s: str | None) -> None:
        try:
            if n and s is None or n > 3 and -n + 2 * n == 1.5:
                pass
            self.value = c
            print(c.ok)
        except ValueError:
            pass


def __main__() -> int:
    return 0
