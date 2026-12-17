# natpy-test: kind=error expect=error
# summary: a required argument is missing at a call site
# expect-error: missing
from __future__ import annotations


def f(x: int, y: int) -> int:
    return x + y


result: int = f(1)   # required parameter 'y' has no value
