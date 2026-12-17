# natpy-test: kind=error expect=error error-stage=check
# summary: item assignment on a str is rejected: str declares no __setitem__
# expect-error: 'str' object does not support item assignment
from __future__ import annotations


def __main__() -> int:
    s: str = "abc"
    s[0] = "x"
    return 0
