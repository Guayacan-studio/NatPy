# natpy-test: kind=error expect=error
# summary: `is`/`is not` between numeric values is a compile-time error --
#          CPython's own answer there is a small-int interning artifact, and a
#          flat int64_t/double has no object identity to compare at all
# expect-error: 'is' compares object identity, which a fixed tuple does not have
# expect-error: compares object identity
from __future__ import annotations


def __main__() -> int:
    a: int = 300
    b: int = 300
    if a is b:
        return 1
    return 0


def same_pair(a: tuple[int, str], b: tuple[int, str]) -> bool:
    return a is b
