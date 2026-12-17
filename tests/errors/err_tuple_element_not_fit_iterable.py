# natpy-test: kind=error expect=error
# summary: a fixed tuple passed where an Iterable[int] is expected is converted
#          to a tuple[int, ...] -- every slot must be an int, so a str slot is
#          rejected at compile time
# exercises: 02-runtime-library/tuple.md §6
# expect-error: tuple element of type 'str' does not fit
from __future__ import annotations
from typing import Iterable


def total(xs: Iterable[int]) -> int:
    return sum(xs)


def f() -> int:
    return total((1, "two"))
