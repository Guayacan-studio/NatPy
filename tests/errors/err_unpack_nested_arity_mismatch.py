# natpy-test: kind=error expect=error
# summary: a nested 'for' target whose inner tuple has more names than the
#          tuple the iterated generator yields at that position is rejected at
#          compile time -- zip() of two lists yields tuple[str, int]
# exercises: 03-semantics/control-flow.md §1b
# expect-error: cannot unpack 2 tuple value(s) into 3 target(s)
from __future__ import annotations


def f(names: list[str], values: list[int]) -> None:
    for i, (name, value, extra) in enumerate(zip(names, values)):
        pass
