# natpy-test: kind=error expect=error error-stage=check
# summary: expression-form `x = yield from g()` lexically inside an `except:` body hits the
#          new yield_forbidden_depth_ check in type_expr's Yield/YieldFrom branch, before the
#          existing "no .send()/no delegated return value" diagnostic ever runs
# expect-error: 'yield' is not allowed inside 'except:'/'finally:'
from __future__ import annotations
from typing import Iterator


def leaf() -> Iterator[int]:
    yield 1


def gen() -> Iterator[int]:
    try:
        raise ValueError("boom")
    except ValueError:
        x = yield from leaf()
        yield x


def __main__() -> int:
    return 0
