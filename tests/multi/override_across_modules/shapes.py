from __future__ import annotations

UNIT: int = 4


class Mark:
    pass


class Shape:
    def scale(self, n: int) -> str:
        return f"shape {n}"

    def tag(self, m: Mark, *, k: int = UNIT) -> str:
        return f"tag {k}"


class Holder[T]:
    def put(self, x: T) -> str:
        return "holder"
