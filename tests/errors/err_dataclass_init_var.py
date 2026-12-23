# natpy-test: kind=error expect=error
# summary: InitVar fields are not supported, so `__post_init__` takes no parameters
# exercises: 01-type-system/dataclasses.md §6a
# expect-error: '__post_init__' of dataclass 'P' takes no parameters besides 'self': InitVar fields are not supported
from __future__ import annotations

from dataclasses import InitVar, dataclass


@dataclass
class P:
    a: int
    b: InitVar[int]

    def __post_init__(self, b: int) -> None:
        self.a = b


def __main__() -> int:
    return P(1, 2).a
