# natpy-test: kind=error expect=error error-stage=check
# summary: calling a mutator (.append) on a bytes value is a compile-time error -- bytes declares no mutators (collections.md §8)
# expect-error: 'bytes' object has no attribute 'append'
from __future__ import annotations


def __main__() -> int:
    data: bytes = b"ab"
    data.append(1)
    return 0
