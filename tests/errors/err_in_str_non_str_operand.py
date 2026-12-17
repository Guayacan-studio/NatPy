# natpy-test: kind=error expect=error
# summary: `x in some_str` is a substring test, so a non-str left operand is rejected at
#          compile time -- CPython raises TypeError for it at runtime, always
# expect-error: requires string as left operand
from __future__ import annotations


def __main__() -> int:
    text: str = "abc"
    found: bool = 1 in text
    return 0
