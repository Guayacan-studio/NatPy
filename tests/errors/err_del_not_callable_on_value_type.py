# natpy-test: kind=error expect=error
# summary: a @value_type's `__del__` lowers into its C++ destructor and has no method form, so calling it is
#   rejected (a reference class's `__del__` is an ordinary method, dunder-methods.md §1).
# exercises: 03-semantics/dunder-methods.md §1
# expect-error: not callable on a @value_type
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@dataclass
@value_type
class Token:
    v: int

    def __del__(self) -> None:
        pass


def __main__() -> int:
    t = Token(1)
    t.__del__()
    return 0
