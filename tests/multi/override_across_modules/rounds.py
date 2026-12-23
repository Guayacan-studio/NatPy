from __future__ import annotations

from shapes import Holder, Mark, Shape, Tagged, Unit


class Round(Shape):
    def scale(self, n: int, by: int = 3) -> str:
        return f"round {n} {by}"

    def tag(self, m: Mark | None, *, k: int = 6, j: str = "j") -> str:
        return f"round {m is None} {k} {j}"


class Counter[T](Holder[T]):
    def put(self, x: T, times: int = 2) -> str:
        return f"counter {times}"


class Metre(Unit):
    @staticmethod
    def symbol() -> str:
        return "m"

    @classmethod
    def named(cls, n: int, long: bool = True) -> str:
        return f"metre {n} {long}"

    def __bool__(self) -> bool:
        return False

    def __radd__(self, o: Unit) -> str:
        return "Metre.radd"

    def __ne__(self, o: object) -> bool:
        return True


class Marked(Tagged, Metre):
    pass
