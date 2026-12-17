# natpy-test: kind=error expect=error error-stage=resolve
# summary: an Enum member repeating an earlier member's value is an alias in CPython (the same object, skipped by iteration) -- not supported, rejected rather than lowered to two distinct members
# expect-error: enum member 'Shade.LIME' repeats the value of 'GREEN'
from __future__ import annotations

from enum import Enum


class Shade(Enum):
    RED = 1
    GREEN = 2
    LIME = 2


def __main__() -> int:
    return Shade.LIME.value
