# The module declaring the @value_type class this fixture's consumer
# illegally overrides a method of, from across a module boundary.
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@dataclass(frozen=True)
@value_type
class Base:
    x: int

    def greet(self) -> None:
        pass
