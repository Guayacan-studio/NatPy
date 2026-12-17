from __future__ import annotations


class Base:
    label: str
    tag: int
    weight: int

    # `weight` is never named by `Mid`'s own params below -- a subset-forward
    # hop must fill it from this default, not bail just because `Mid` doesn't
    # declare it at all.
    def __init__(self, label: str = "", tag: int = 0, weight: int = 7) -> None:
        self.label = label
        self.tag = tag
        self.weight = weight
