# natpy-test: kind=error expect=error
# summary: an unpacking target with two starred elements at one level is
#          rejected -- there is no single way to split the value between them
# exercises: 02-runtime-library/tuple.md §4a
# expect-error: multiple starred expressions
from __future__ import annotations


def f() -> None:
    first, *middle, *rest = [1, 2, 3, 4]
