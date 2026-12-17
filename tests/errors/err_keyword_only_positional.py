# natpy-test: kind=error expect=error
# summary: a keyword-only parameter (after a bare `*`) cannot be supplied positionally
# expect-error: positional
# exercises: functions-and-calls.md §8
from __future__ import annotations


def scaled(x: int, *, factor: int = 2) -> int:
    return x * factor


result: int = scaled(5, 3)   # factor is keyword-only; illegal to pass positionally
