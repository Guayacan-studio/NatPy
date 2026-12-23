from __future__ import annotations

from kinds import Leaf, Node
from shapes import Shape, Visitor, visit_all


class Count(Visitor[int]):
    def leaf(self, name: str) -> int:
        return 1

    def node(self, kids: list[Shape]) -> int:
        return sum(visit_all(kids, self))


class Text(Visitor[str]):
    def leaf(self, name: str) -> str:
        return name

    def node(self, kids: list[Shape]) -> str:
        return "[" + ",".join(visit_all(kids, self)) + "]"


class Twice(Node):
    def accept[R](self, v: Visitor[R]) -> R:
        super().accept(v)
        return Node.accept(self, v)


def __main__() -> int:
    tree: Shape = Node([Leaf("a"), Twice([Leaf("b"), Leaf("c")])])
    print(tree.accept(Count()) + 1, tree.accept(Text()).upper())
    return 0
