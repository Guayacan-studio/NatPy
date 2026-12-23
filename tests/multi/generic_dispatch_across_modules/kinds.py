from __future__ import annotations

from shapes import Shape, Visitor


class Leaf(Shape):
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def accept[R](self, v: Visitor[R]) -> R:
        return v.leaf(self.name)


class Node(Shape):
    kids: list[Shape]

    def __init__(self, kids: list[Shape]) -> None:
        self.kids = kids

    def accept[R](self, v: Visitor[R]) -> R:
        return v.node(self.kids)
