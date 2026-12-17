# natpy-test: kind=error expect=error error-stage=check
# summary: statement-form `yield from` lexically inside an `except:` body is a compile error --
#          desugar_yield_from.cpp lowers it to a `for`/`yield` at the original span before the
#          checker ever sees it, so it hits the same diagnostic as a plain `yield`
# expect-error: 'yield' is not allowed inside 'except:'/'finally:'
from __future__ import annotations
from typing import Iterator


def leaf() -> Iterator[int]:
    yield 1


def gen() -> Iterator[int]:
    try:
        raise ValueError("boom")
    except ValueError:
        yield from leaf()


def __main__() -> int:
    return 0
