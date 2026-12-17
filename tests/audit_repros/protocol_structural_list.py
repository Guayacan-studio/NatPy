# A list display of classes that structurally satisfy a Protocol is rejected:
#   "incompatible type: 'Sprite' is not assignable to 'Drawable'"
# CPython prints: ***|[hi]
from __future__ import annotations
from typing import Protocol


class Drawable(Protocol):
    def draw(self) -> str: ...


class Sprite:
    def draw(self) -> str:
        return "***"


class Text:
    def draw(self) -> str:
        return "[hi]"


def render(items: list[Drawable]) -> str:
    return "|".join(i.draw() for i in items)


def __main__() -> int:
    print(render([Sprite(), Text()]))
    return 0
