from __future__ import annotations
from defs import Middle


class Leaf(Middle):
    def __init__(self) -> None:
        super().__init__()


def __main__() -> int:
    leaf: Leaf = Leaf()
    assert leaf.value == 7
    return 0
