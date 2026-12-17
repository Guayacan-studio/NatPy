# natpy-test: kind=error expect=error error-stage=check
# summary: statement-form `yield` lexically inside an `except:` body is a compile error --
#          NatPy generators never support `.throw()`/`.send()`, so it could never be resumed
# expect-error: 'yield' is not allowed inside 'except:'/'finally:'
from __future__ import annotations
from typing import Iterator


def gen() -> Iterator[int]:
    try:
        raise ValueError("boom")
    except ValueError:
        yield 1


def __main__() -> int:
    return 0
