# natpy-test: kind=error expect=error error-stage=check
# summary: `del b[a:b]` on bytes is rejected like `del b[i]`
# expect-error: does not define '__delitem__'
from __future__ import annotations


def __main__() -> int:
    data: bytes = b"ab"
    del data[0:1]
    return 0
