# natpy-test: kind=error expect=error
# summary: an enum member is a constant that fits int64, or a str
# expect-error: enum member 'CALLED' on class 'Plain' must be assigned a constant int/str literal
# expect-error: enum member 'TUPLE' on class 'Plain' must be assigned a constant int/str literal
# expect-error: enum member 'NOTHING' on class 'Plain' must be assigned a constant int/str literal
# expect-error: enum member 'REAL' on class 'Plain' must be assigned a constant int/str literal
# expect-error: enum member 'MINUS_REAL' on class 'Plain' must be assigned a constant int/str literal
# expect-error: enum member 'MINUS_TEXT' on class 'Plain' must be assigned a constant int/str literal
# expect-error: enum member 'AUTO_ARGUMENT' on class 'Plain' must be assigned a constant int/str literal
# expect-error: 'Plain.annotated' is an enum member, whose type is the enum itself: write it without an annotation ('annotated = ...')
# expect-error: 'Plain.shared' is an enum member, whose type is the enum itself: write it without an annotation ('shared = ...')
# expect-error: enum member 'CALLED' on class 'Text' must be assigned a constant int/str literal
# expect-error: enum member 'JOINED' on class 'Text' must be assigned a constant int/str literal
# expect-error: enum member 'NUMBER' on StrEnum class 'Text' must be assigned a constant str literal (value-vs-reference.md §7)
# expect-error: enum member 'TEXT' on IntEnum class 'Number' must be assigned a constant int literal (value-vs-reference.md §7)
# expect-error: enum member 'UNKNOWN' on class 'Number' must be assigned a constant int/str literal
# expect-error: enum member 'MINUS' on class 'Number' must be assigned a constant int/str literal
# expect-error: enum member 'LEFT' on class 'Number' must be assigned a constant int/str literal
# expect-error: enum member 'RIGHT' on class 'Number' must be assigned a constant int/str literal
# expect-error: enum member 'NEGATED' on class 'Number' must be assigned a constant int/str literal
# expect-error: enum member 'POWER' on class 'Number' must be assigned a constant int/str literal
# expect-error: enum member 'DIVIDED' on class 'Number' must be assigned a constant int/str literal
# expect-error: enum member 'Unique.B' repeats the value of 'A', which makes it an alias of 'A' in CPython
# expect-error: enum member 'AFTER' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'ABOVE' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'MORE' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'BELOW' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'LESS' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'MINUS_MIN' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'OVER' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'PRODUCT_A' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'PRODUCT_B' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'PRODUCT_C' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'PRODUCT_D' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'SHIFT_NEGATIVE' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'SHIFT_FAR' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'SHIFT_OF_NEGATIVE' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'SHIFT_OUT' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'RIGHT_NEGATIVE' on class 'Limits' must be assigned a constant int/str literal
# expect-error: enum member 'BY_ZERO' on class 'Limits' must be assigned a constant int/str literal
from __future__ import annotations

import enum
from dataclasses import dataclass
from enum import Enum, IntEnum, StrEnum, auto
from typing import ClassVar


class Plain(Enum):
    CALLED = str(3)
    TUPLE = (1, 2)
    NOTHING = None
    REAL = 1.5
    MINUS_REAL = -1.5
    MINUS_TEXT = -"a"
    AUTO_ARGUMENT = auto(3)
    annotated: int = 3
    shared: ClassVar[int] = 4


class Text(StrEnum):
    CALLED = str(3)
    JOINED = "a" + "b"
    NUMBER = 1


class Number(IntEnum):
    TEXT = "a"
    UNKNOWN = missing
    MINUS = -missing
    LEFT = missing + 1
    RIGHT = 1 + missing
    NEGATED = not 1
    POWER = 2**3
    DIVIDED = 7 / 2


@enum.unique
class Unique(StrEnum):
    A = "a"
    B = "a"


class Limits(IntEnum):
    MAX = 9223372036854775807
    AFTER = auto()
    ABOVE = MAX + 1
    MORE = MAX - (0 - 1)
    MIN = 0 - 9223372036854775807 - 1
    BELOW = MIN + (0 - 1)
    LESS = MIN - 1
    MINUS_MIN = -MIN
    OVER = MIN // (0 - 1)
    PRODUCT_A = 4294967296 * 2
    PRODUCT_B = 2 * 4294967296
    PRODUCT_C = (0 - 4294967296) * 2
    PRODUCT_D = 2 * (0 - 4294967296)
    SHIFT_NEGATIVE = 1 << (0 - 1)
    SHIFT_FAR = 1 << 63
    SHIFT_OF_NEGATIVE = (0 - 3) << 2
    SHIFT_OUT = 3 << 62
    RIGHT_NEGATIVE = 1 >> (0 - 1)
    BY_ZERO = 1 // 0
    HALF_MIN = MIN // 2


class Spelled(enum.Enum):
    A = enum.auto()


def __main__() -> int:
    return 0
