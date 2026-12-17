# natpy-test: kind=error expect=error error-stage=check
# summary: item assignment on bytes is rejected: bytes declares no __setitem__
# expect-error: 'bytes' object does not support item assignment
from __future__ import annotations


def __main__() -> int:
    data: bytes = b"ab"
    data[0] = 1
    return 0
