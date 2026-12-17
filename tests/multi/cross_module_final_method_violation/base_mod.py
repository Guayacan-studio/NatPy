# The module declaring the class with a @final method (the class itself is
# NOT @final -- only `foo` is) this fixture's consumer illegally overrides
# from across a module boundary.
from __future__ import annotations
from typing import final


class Base:
    @final
    def foo(self) -> int:
        return 1
