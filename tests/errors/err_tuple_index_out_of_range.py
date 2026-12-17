# natpy-test: kind=error expect=error
# summary: a literal index past either end of a fixed tuple is rejected at
#          compile time (mypy's "Tuple index out of range"), negative indices
#          counting from the end
# exercises: 02-runtime-library/tuple.md §4
# expect-error: tuple index out of range: index -3
from __future__ import annotations


def f(t: tuple[int, str]) -> int:
    return t[-3]
