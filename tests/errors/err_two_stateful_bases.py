# natpy-test: kind=error expect=error
# summary: instance state comes from at most one base; a class whose two bases both declare fields (one of them
#   through an ancestor) is a diagnostic, while field-less mixins next to the stateful base stay legal
# exercises: 01-type-system/classes-inheritance.md
# expect-error: inherits instance state from more than one base
from __future__ import annotations


class Point:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


class Named:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


class Labelled(Named):
    def label(self) -> str:
        return self.name


class Describe:
    def describe(self) -> str:
        return "mixin"


class Fine(Describe, Point):
    pass


class Broken(Point, Labelled):
    pass


def __main__() -> int:
    return Fine(1).x
