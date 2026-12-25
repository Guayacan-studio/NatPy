# natpy-test: kind=error expect=error error-stage=check
# summary: every tuple target of a chained assignment takes the value's items, so each checks them against its own names
# expect-error: incompatible type: 'str' is not assignable to 'int'
# expect-error: incompatible type: 'int' is not assignable to 'str'
from __future__ import annotations


def of_a_display() -> str:
    n, s = 4, "q"
    a, b = n, s = "x", 5
    return f"{a}{b}{n}{s}"


def __main__() -> int:
    return len(of_a_display())
