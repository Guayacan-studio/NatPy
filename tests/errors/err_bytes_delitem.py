# natpy-test: kind=error expect=error error-stage=check
# summary: `del` on a type without __delitem__ is a diagnostic, never a silent no-op
# expect-error: cannot delete subscript: class 'bytes' does not define '__delitem__'
from __future__ import annotations


def __main__() -> int:
    data: bytes = b"ab"
    del data[0]
    return 0
