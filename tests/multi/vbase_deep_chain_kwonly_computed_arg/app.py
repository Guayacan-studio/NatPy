from __future__ import annotations
from typing import final
from mid_mod import Mid


# `Leaf`, a further cross-module subclass, is forced by C++'s virtual-base-init rule to
# initialize `Base` directly itself -- it can't see `Mid.__init__`'s own compiled body, so it
# must call `Mid::__vbase_arg_b`/`Mid::__vbase_arg_items` (collect_transitive_vbase_inits) to
# recompute `Base`'s `b`/`items` arguments. Both helpers take `Mid`'s own kwonly params
# packed into one `Mid::__init____KwOnly` struct argument -- the call site must build that
# same packed literal, not thread `x`/`items` through as two separate positional arguments.
@final
class Leaf(Mid):
    def __init__(self, x: int) -> None:
        super().__init__(x=x, items=[x, x + 1])


def __main__() -> int:
    leaf = Leaf(5)
    assert leaf.a == 5
    assert leaf.b == 6
    assert leaf.items == [5, 6]
    return 0
