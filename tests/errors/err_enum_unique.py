# natpy-test: kind=error expect=error
# summary: @enum.unique rejects an IntEnum whose member repeats a value (an alias without the decorator)
# exercises: 01-type-system/value-vs-reference.md §7
# expect-error: enum member 'Level.TOP' repeats the value of 'HIGH'
from __future__ import annotations
import enum
from enum import IntEnum


@enum.unique
class Level(IntEnum):
    LOW = 1
    HIGH = 2
    TOP = 2


def __main__() -> int:
    return 0
