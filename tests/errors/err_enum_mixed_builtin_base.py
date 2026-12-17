# natpy-test: kind=error expect=error
# summary: mixing a built-in int/str base with Enum is rejected; use
#   IntEnum/StrEnum instead
# expect-error: IntEnum
from __future__ import annotations
from enum import Enum


class Color(int, Enum):
    RED = 1
    GREEN = 2
