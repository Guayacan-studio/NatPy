# natpy-test: kind=error expect=error
# summary: a @property setter on a @value_type class is rejected -- a
#   @value_type is frozen (no setters), so a @property on one may only be a
#   getter (value-vs-reference.md §7).
# expect-error: cannot have a @property setter
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@dataclass(frozen=True)
@value_type
class Meters:
    v: float

    @property
    def cm(self) -> float:
        return self.v * 100.0

    @cm.setter
    def cm(self, value: float) -> None:  # setter on a frozen value type -> error
        self.v = value / 100.0
