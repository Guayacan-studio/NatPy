# natpy-test: kind=error expect=error
# summary: a bare str cannot be an element of a list[StrEnum] literal
# expect-error: cannot assign 'str' to 'MyStr'
from __future__ import annotations
from enum import StrEnum, auto


class MyStr(StrEnum):
    A0 = auto()


def __main__() -> int:
    names: list[MyStr] = ["raw"]
    return len(names)
