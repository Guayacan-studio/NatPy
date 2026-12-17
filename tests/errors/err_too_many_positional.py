# natpy-test: kind=error expect=error
# summary: more positional arguments than parameters at a call site
# expect-error: positional
from __future__ import annotations


def f(x: int, y: int) -> int:
    return x + y


result: int = f(1, 2, 3)   # f accepts only two parameters
