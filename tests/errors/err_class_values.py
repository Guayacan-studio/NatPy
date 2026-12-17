# natpy-test: kind=error expect=error error-stage=check
# summary: class values -- an erased IntEnum/StrEnum has no run-time class object, so naming one as a value (a `type`
#   local, `print`, a member lookup by name) is a compile error while its attributes, calls, iteration and `list(...)`
#   stay legal; a `type[C]` value cannot be called to construct a C
# exercises: 01-type-system/value-vs-reference.md, 01-type-system/runtime-type-info.md
# expect-error: a class value is not available on 'Color'
# expect-error: cannot call the class value 't'
from __future__ import annotations

from enum import IntEnum


class Color(IntEnum):
    RED = 1
    BLUE = 2


def colors() -> int:
    total = len(list(Color)) + Color(2) + Color.RED + len(Color.__members__)
    for c in Color:
        total += c
    t: type = Color
    print(Color, Color["RED"])
    return total if t is not None else 0


class Shape:
    pass


def make(t: type[Shape]) -> Shape:
    return t()


def __main__() -> int:
    return 0 if colors() > 0 else 1
