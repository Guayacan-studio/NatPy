# natpy-test: kind=error expect=error error-stage=check
# summary: an `async def` that may end without the value it declares
# exercises: 03-semantics/async.md §3
# expect-error: missing return statement: 'missing' can reach the end of its body without returning a value
from __future__ import annotations


async def missing(b: bool) -> int:
    if b:
        return 1


def __main__() -> int:
    return 0
