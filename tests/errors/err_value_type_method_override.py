# natpy-test: kind=error expect=error
# summary: a value type subclass may not override a base method
# expect-error: override
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@dataclass(frozen=True)
@value_type
class Base:
    x: int

    def greet(self) -> None:
        pass


@dataclass(frozen=True)
@value_type
class Child(Base):
    y: int

    def greet(self) -> None:   # overriding a method on a value type -> rejected
        pass
