from __future__ import annotations
from facade import Core
from pkg.impl import Core as C2


class Leaf:
    core: Core
    other: C2 | None

    def __init__(self, c: Core) -> None:
        self.core = c
        self.other = None

    def take(self, c: C2) -> Core:
        self.other = c
        return c


def build(n: int) -> Leaf:
    return Leaf(Core(n))
