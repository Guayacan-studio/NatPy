# natpy-test: kind=error expect=error
# summary: decorating with a name that is not a valid user-defined decorator
#   definition (no such same-module function matching the §3 contract) is rejected
# expect-error: is not a valid user-defined decorator definition
from __future__ import annotations
from functools import wraps
from typing import Callable


@mi_decorador
def f(x: int) -> int:
    return x