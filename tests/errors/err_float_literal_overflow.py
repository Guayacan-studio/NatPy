# natpy-test: kind=error expect=error error-stage=parse
# summary: a source-level float literal token that overflows to +/-inf (e.g.
#          1e400) is a compile error, deliberately diverging from CPython
#          (where `1e400 == inf` silently) -- see
#          docs/04-compiler-internals/known-gaps.md's entry #8 and
#          docs/03-semantics/dunder-methods.md's __int__/__float__ section.
#          `float("1e400")`/`float("inf")` (a runtime string parse,
#          natpy_rt/numeric.h's natpy_parse_float) is the supported way to
#          obtain +/-inf, matching CPython's own `float("inf")` exactly.
# expect-error: overflows to inf
from __future__ import annotations


def f() -> None:
    x: float = 1e400
    print(x)
