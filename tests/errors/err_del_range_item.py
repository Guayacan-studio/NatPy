# natpy-test: kind=error expect=error error-stage=check
# summary: `del r[i]` on a range is a diagnostic (range declares no __delitem__)
# expect-error: cannot delete subscript: class 'range' does not define '__delitem__'
from __future__ import annotations


def __main__() -> int:
    r: range = range(3)
    del r[0]
    return 0
