# natpy-test: kind=error expect=error error-stage=check
# summary: bytes has no copy() -- only bytearray does (collections.md §8)
# expect-error: 'bytes' object has no attribute 'copy'
from __future__ import annotations


def __main__() -> int:
    data: bytes = b"ab"
    other = data.copy()
    return 0
