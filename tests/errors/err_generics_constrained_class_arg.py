# natpy-test: kind=error expect=error error-stage=check
# summary: a constrained type parameter (`class KeyFrames[TVal: (float, Vec2)]`, generics.md
#   §6) admits exactly the members of its set -- instantiating the class with a type outside
#   it (`KeyFrames[str]`) is a compile-time error naming the admissible set, not a C++
#   template diagnostic
# exercises: sema/types.cpp's resolve_subscript constrained-set check (constrained_type_arg_violation)
# expect-error: type argument 'str' is not a member of the constraint set of type parameter 'TVal' of 'KeyFrames' -- must be one of (float, Vec2)
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@value_type
@dataclass(frozen=True)
class Vec2:
    x: float = 0.0
    y: float = 0.0


class KeyFrames[TVal: (float, Vec2)]:
    value: TVal

    def __init__(self, value: TVal) -> None:
        self.value = value


def __main__() -> int:
    ks: KeyFrames[str] = KeyFrames("a")
    return 0
