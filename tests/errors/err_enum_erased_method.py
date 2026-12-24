# natpy-test: kind=error expect=error
# summary: an IntEnum/StrEnum declares no methods of its own, and a member has only those of the int/str it is
# expect-error: 'Color' cannot declare methods
# expect-error: 'str' object has no attribute 'shout'
# expect-error: 'Color' object has no attribute 'loud'
from __future__ import annotations
from enum import StrEnum


class Color(StrEnum):
    RED = "red"

    def bright(self) -> str:
        return "bright"


def __main__() -> int:
    print(Color.RED.shout())
    later = Color.RED.loud
    return 0
