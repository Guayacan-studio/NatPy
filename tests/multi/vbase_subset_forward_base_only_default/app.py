from __future__ import annotations
from mid_mod import Mid


class Leaf(Mid):
    def __init__(self, x: int, label: str = "") -> None:
        super().__init__(x, label=label, tag=x)


def __main__() -> int:
    # `weight` was never named by `Mid`'s own super().__init__() forward --
    # a statically-provable hop must still leave it at `Base`'s own default
    # (7) rather than refusing to compile the whole chain.
    leaf = Leaf(3, "hi")
    assert leaf.label == "hi"
    assert leaf.tag == 3
    assert leaf.weight == 7
    print(leaf.label, leaf.tag, leaf.weight)
    return 0
