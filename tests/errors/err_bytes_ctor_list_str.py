# natpy-test: kind=error expect=error error-stage=check
# summary: bytes(["a"]): the iterable must yield ints
# expect-error: accepts argument types (list[str])
from __future__ import annotations


def __main__() -> int:
    value = bytes(["a"])
    return 0
