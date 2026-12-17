# natpy-test: kind=error expect=error
# summary: typing.NamedTuple is not supported, and the diagnostic names the replacement (a frozen dataclass, or a plain tuple)
# expect-error: cannot import name 'NamedTuple' from 'typing'
# expect-error: write a frozen '@dataclass'
from __future__ import annotations
from typing import NamedTuple


class Point(NamedTuple):
    x: int
    y: int


def __main__() -> int:
    return Point(1, 2).x
