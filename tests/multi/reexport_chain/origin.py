# `reexport_chain`: the module where every symbol is really declared.
from __future__ import annotations


class Widget:
    size: int

    def __init__(self, size: int) -> None:
        self.size = size

    def area(self) -> int:
        return self.size * self.size


def make_widget(size: int) -> Widget:
    return Widget(size)


DEFAULT_SIZE: int = 4

type WidgetPair = tuple[Widget, Widget]
