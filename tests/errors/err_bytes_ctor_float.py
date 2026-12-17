# natpy-test: kind=error expect=error error-stage=check
# summary: bytes(1.5): no constructor form accepts a float
# expect-error: accepts argument types (float)
from __future__ import annotations


def __main__() -> int:
    value = bytes(1.5)
    return 0
