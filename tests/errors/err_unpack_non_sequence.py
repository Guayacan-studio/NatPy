# natpy-test: kind=error expect=error
# summary: unpacking a value that is neither a tuple nor a sequence (here a
#          set, which has no stable order or index) is rejected with a clear
#          diagnostic rather than emitted
# exercises: 02-runtime-library/tuple.md §4a
# expect-error: only a tuple, a list or another sequence can be unpacked
from __future__ import annotations


def f(s: set[int]) -> None:
    a, b = s
