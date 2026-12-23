from __future__ import annotations

from shapes import Holder, Mark, Shape


class Round(Shape):
    def scale(self, n: int, by: int = 3) -> str:
        return f"round {n} {by}"

    def tag(self, m: Mark | None, *, k: int = 6, j: str = "j") -> str:
        return f"round {m is None} {k} {j}"


class Counter[T](Holder[T]):
    def put(self, x: T, times: int = 2) -> str:
        return f"counter {times}"
