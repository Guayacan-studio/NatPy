# natpy-test: kind=error expect=error error-stage=check
# summary: a str value cannot fill a dict[str, float] display value slot
# expect-error: incompatible type
from __future__ import annotations

def __main__() -> int:
    d: dict[str, float] = {"a": 1, "b": "x"}
    return 0
