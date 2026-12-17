# natpy-test: kind=error expect=error error-stage=check
# summary: a str element cannot fill a list[float] display slot
# expect-error: incompatible type
from __future__ import annotations

def __main__() -> int:
    xs: list[float] = [1, "a"]
    return 0
