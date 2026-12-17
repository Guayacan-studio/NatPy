from __future__ import annotations
from mid_mod import Mid


# `Leaf`'s own super().__init__() call to `Mid` is BARE (zero arguments) --
# every one of `Mid`'s own params (label/tag) is left at `Mid`'s declared
# default, which `Mid`'s own super().__init__(label=label, tag=tag) then
# forwards on to `Base`. The virtual-base initializer NatPy's most-derived
# class must emit for `Base` therefore needs `Mid`'s defaults, not `Base`'s
# own (different) defaults.
class Leaf(Mid):
    def __init__(self) -> None:
        super().__init__()


def __main__() -> int:
    leaf = Leaf()
    assert leaf.label == "mid-default"
    assert leaf.tag == 9
    print(leaf.label, leaf.tag)
    return 0
