# natpy-test: kind=error expect=error error-stage=check
# summary: no overload accepts a display whose element fits none of the slots
# expect-error: no @overload of 'pick' accepts
from __future__ import annotations

from typing import overload


@overload
def pick(x: list[float]) -> int: ...
@overload
def pick(x: dict[str, float]) -> int: ...
def pick(x: list[float] | dict[str, float]) -> int:
    return len(x)


def __main__() -> int:
    pick({"a": "x"})
    return 0
