# natpy-test: kind=error expect=error error-stage=check
# summary: max()/min()'s 2+-positional-argument argc-dispatch shape
#   (checker.cpp, mirroring range()'s own precedent) has no callable slot to
#   route a `key=` through -- reject it at compile time rather than silently
#   ignoring the keyword (this shape's call binding never inspects kw_args
#   otherwise). `key=`/`default=` remain supported on the single-iterable
#   form only (builtins_max_min_default_key.py).
# exercises: 05-stdlib/builtins.md
# expect-error: does not support keyword arguments
from __future__ import annotations


def neg(x: int) -> int:
    return -x


def __main__() -> int:
    a = max(3, 7, key=neg)
    return 0
