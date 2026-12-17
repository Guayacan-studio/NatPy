from __future__ import annotations
from typing import final
from mid_mod import Mid


@final
class Leaf(Mid):
    def __init__(self, x: int) -> None:
        super().__init__(x)


def __main__() -> int:
    leaf = Leaf(5)
    assert leaf.items == [5, 6]
    return 0
