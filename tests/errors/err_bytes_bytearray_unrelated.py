# natpy-test: kind=error expect=error error-stage=check
# summary: bytes and bytearray are siblings -- neither converts to the other
# expect-error: 'bytearray' is not assignable to 'bytes'
from __future__ import annotations


def __main__() -> int:
    value: bytes = bytearray(b"a")
    return 0
