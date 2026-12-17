# natpy-test: kind=error expect=error
# summary: every enum class is implicitly final -- subclassing one is rejected
# expect-error: final
from __future__ import annotations
from enum import Enum


class Color(Enum):
    RED = "red"
    GREEN = "green"


class MoreColors(Color):
    BLUE = "blue"
