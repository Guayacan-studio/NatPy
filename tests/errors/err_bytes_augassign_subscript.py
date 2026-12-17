# natpy-test: kind=error expect=error error-stage=check
# summary: augmented assignment to a bytes item reuses the __setitem__ resolution, so it is rejected too
# expect-error: 'bytes' object does not support item assignment
from __future__ import annotations


def __main__() -> int:
    data: bytes = b"ab"
    data[0] += 1
    return 0
