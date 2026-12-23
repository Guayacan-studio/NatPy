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


class Unit:
    @staticmethod
    def symbol() -> str:
        return "u"

    @classmethod
    def named(cls, n: int) -> str:
        return f"unit {n}"

    def show(self) -> str:
        return self.symbol() + self.named(1) + ("+" if self else "-")

    def __add__(self, o: Unit) -> str:
        return "Unit.add"

    def __eq__(self, o: object) -> bool:
        return isinstance(o, Unit)

    def __hash__(self) -> int:
        return 1


class Tagged:
    def show(self) -> str:
        return "tagged"


def join(a: Unit, b: Unit) -> str:
    return f"{a + b} {a == b} {a != b}"


class Slots:
    cls: type[Unit]

    def __init__(self, cls: type[Unit]) -> None:
        self.cls = cls
