# natpy-test: kind=error expect=error
# summary: an enum-kind parameter on a virtual method is rejected -- a C++ member template cannot be virtual
# expect-error: which cannot be virtual
from __future__ import annotations
from enum import Enum, auto


class Mode(Enum):
    M0 = auto()


class Handler:
    def handle(self, v: Enum) -> str:
        return v.name


def __main__() -> int:
    return 0
