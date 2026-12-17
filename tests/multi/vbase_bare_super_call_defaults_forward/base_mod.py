from __future__ import annotations


class Base:
    label: str
    tag: int

    def __init__(self, label: str = "", tag: int = 0) -> None:
        self.label = label
        self.tag = tag
