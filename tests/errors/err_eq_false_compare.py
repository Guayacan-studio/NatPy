# natpy-test: kind=error expect=error
# summary: using == on a value type declared with eq=False, or != on a plain @value_type class with no __eq__
# expect-error: the @value_type 'Plain' has no '__eq__', so its values cannot be compared with '!='
# expect-error: eq
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@dataclass(frozen=True, eq=False)
@value_type
class Token:
    id: int


t1: Token = Token(1)
t2: Token = Token(1)
result: bool = t1 == t2   # eq=False deletes the comparison operators


@value_type
class Plain:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


def differs(a: Plain, b: Plain) -> bool:
    return a != b
