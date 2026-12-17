# natpy-test: kind=error expect=error
# summary: a default value's call is bound to the callee's parameters, so a
#   keyword naming none of them is rejected instead of being dropped
# expect-error: passes keyword argument 'height', which the callee has no parameter for
from __future__ import annotations


class Box:
    width: int

    def __init__(self, width: int = 1) -> None:
        self.width = width


def draw(box: Box = Box(height=2)) -> int:
    return box.width
