# natpy-test: kind=error expect=error error-stage=check
# summary: `del s[i]` on a str is a diagnostic (str declares no __delitem__)
# expect-error: cannot delete subscript: class 'str' does not define '__delitem__'
from __future__ import annotations


def __main__() -> int:
    s: str = "abc"
    del s[0]
    return 0
