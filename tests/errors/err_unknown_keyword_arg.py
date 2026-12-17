# natpy-test: kind=error expect=error
# summary: unknown keyword argument name at a call site
# expect-error: keyword
from __future__ import annotations


def f(x: int, y: int) -> int:
    return x + y


result: int = f(x=1, z=2)   # 'z' is not a parameter of f
