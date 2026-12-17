# natpy-test: kind=error expect=error
# summary: a call-site `*expr` spread cannot fill a fixed (non-`*args`)
#   positional parameter -- its element count isn't known at compile time,
#   so it can't be statically divided between fixed parameters. Must be a
#   clear diagnostic, not a silent miscompile.
# exercises: docs/03-semantics/functions-and-calls.md §3/§8
# expect-error: cannot spread
from __future__ import annotations


def f(a: int, b: int) -> int:
    return a + b


def make_seq() -> list[int]:
    out: list[int] = []
    out.append(1)
    out.append(2)
    return out


def __main__() -> int:
    seq: list[int] = make_seq()
    return f(*seq)
