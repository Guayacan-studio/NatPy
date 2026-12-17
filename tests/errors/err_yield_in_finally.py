# natpy-test: kind=error expect=error error-stage=check
# summary: statement-form `yield` lexically inside a `finally:` body is a compile error --
#          NatPy generators never support `.throw()`/`.send()`, so it could never be resumed
# expect-error: 'yield' is not allowed inside 'except:'/'finally:'
from __future__ import annotations
from typing import Iterator


def gen() -> Iterator[int]:
    try:
        yield 1
    finally:
        yield 2


def __main__() -> int:
    return 0
