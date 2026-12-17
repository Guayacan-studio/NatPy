# A base class of a, and a subclass of b's `Holder` (whose constructor is out of line).
from __future__ import annotations
from a import X, Gadget
from b import Holder


class Wrapped(X):
    extra: int

    def __init__(self, v: int) -> None:
        super().__init__(v)
        self.extra = 5

    def bump(self) -> int:
        return super().bump() + self.extra


class Rig(Gadget):
    def power(self) -> int:
        return 100


class SubHolder(Holder):
    tag: int

    def __init__(self, x: X, tag: int) -> None:
        super().__init__(x)
        self.tag = tag

    def total(self) -> int:
        return super().total() + self.tag
