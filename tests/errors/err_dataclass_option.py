# natpy-test: kind=error expect=error
# summary: a @dataclass option that NatPy does not implement, does not exist or is not a literal bool is rejected
# exercises: 01-type-system/classes-inheritance.md §5
# expect-error: @dataclass option 'kw_only=True' is not supported
# expect-error: @dataclass has no option 'frosen'
# expect-error: @dataclass option 'eq' must be a literal True or False
from __future__ import annotations
from dataclasses import dataclass


@dataclass(kw_only=True, slots=False)
class A:
    x: int = 0


@dataclass(frosen=True)
class B:
    x: int = 0


@dataclass(eq=not True)
class C:
    x: int = 0


def __main__() -> int:
    return 0
