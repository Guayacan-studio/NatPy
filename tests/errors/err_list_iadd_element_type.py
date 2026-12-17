# natpy-test: kind=error expect=error error-stage=check
# summary: `xs += ys` checks the operand against the in-place dunder's parameter like any argument (a list[str] into a list[int] failed in C++)
# expect-error: cannot convert 'list[str]' to '_Iterable[int]'
from __future__ import annotations


def __main__() -> int:
    a: list[int] = [1]
    b: list[str] = ["x"]
    a += b
    return len(a)
