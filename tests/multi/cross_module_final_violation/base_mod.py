# The module declaring the @final class this fixture's consumer illegally
# subclasses from across a module boundary.
from __future__ import annotations
from typing import final


@final
class Base:
    x: int
    def __init__(self, x: int) -> None:
        self.x = x
