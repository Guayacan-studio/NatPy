# natpy-test: kind=error expect=error
# summary: a value type may only inherit from another value type
# expect-error: value
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


class Base:          # reference type
    pass


@dataclass(frozen=True)
@value_type
class Child(Base):   # value type inheriting a reference type -> rejected
    x: int
