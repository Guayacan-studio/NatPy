# The base type, its subtypes, and the `list[Base]`-taking API all live in a
# DIFFERENT module from the call sites in main.py -- the shape a real game's UI
# tree has (`Panel(children=[Button(...), TextBlock(...)])` across engine
# modules), which used to need `[cast(UIElement, x), ...]` per element.
from __future__ import annotations


class Widget:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def label(self) -> str:
        return self.tag


class Button(Widget):
    def __init__(self) -> None:
        super().__init__("B")


class TextBlock(Widget):
    def __init__(self) -> None:
        super().__init__("T")


class Panel(Widget):
    children: list[Widget]

    def __init__(self, children: list[Widget]) -> None:
        super().__init__("P")
        self.children = children


def joined(xs: list[Widget]) -> str:
    out: str = ""
    i: int = 0
    while i < len(xs):
        out = out + xs[i].label()
        i = i + 1

    return out
