# natpy-test: kind=error expect=error
# summary: a field a dataclass's `__init__` takes no value for (`init=False`, no default) must be assigned by
#   `__post_init__` on every path, before it is read; a @value_type's own `__init__` assigns its fields likewise
# exercises: 01-type-system/dataclasses.md §6a, 01-type-system/value-vs-reference.md §2a
# expect-error: field 's' of dataclass 'NoPost' has init=False and no default, so a '__post_init__' must assign it
# expect-error: field 's' of class 'SomePath' is not assigned on every path through '__post_init__'
# expect-error: field 's' of class 'Early' is read before '__post_init__' assigns it
# expect-error: field 's' of class 'Sub' is not assigned on every path through '__post_init__'
# expect-error: field 's' of class 'Val' is not assigned on every path through '__init__'
from __future__ import annotations
from dataclasses import dataclass, field
from natpy import value_type


@dataclass
class NoPost:
    a: int
    s: str = field(init=False)


@dataclass
class SomePath:
    a: int
    s: str = field(init=False)

    def __post_init__(self) -> None:
        if self.a > 0:
            self.s = "x"


@dataclass
class Early:
    a: int
    s: str = field(init=False)

    def __post_init__(self) -> None:
        self.a = len(self.s)
        self.s = "x"


@value_type
class Val:
    s: str
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@dataclass
class Sub(SomePath):
    def __post_init__(self) -> None:
        self.a = 2


@dataclass
class Fine:
    a: int = field(init=False)
    b: int
