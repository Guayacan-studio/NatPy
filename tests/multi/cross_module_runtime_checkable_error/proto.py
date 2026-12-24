from typing import Protocol, runtime_checkable


@runtime_checkable
class Drawable(Protocol):
    def draw(self) -> str: ...


def show(a: object) -> str:
    return a.draw() if isinstance(a, Drawable) else "-"
