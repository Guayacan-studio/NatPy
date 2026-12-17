# natpy-test: kind=error expect=error
# summary: a bare str cannot be a value in a dict[K, StrEnum] literal -- the value slot is checked, not just the key
# expect-error: cannot assign 'str' to 'MyStr'
from __future__ import annotations
from enum import StrEnum, auto


class MyStr(StrEnum):
    A0 = auto()


def __main__() -> int:
    by_name: dict[str, MyStr] = {"k": "raw"}
    return len(by_name)
