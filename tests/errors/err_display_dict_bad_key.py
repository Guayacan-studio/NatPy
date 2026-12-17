# natpy-test: kind=error expect=error error-stage=check
# summary: a str key cannot fill a dict[float, str] display key slot
# expect-error: incompatible type
from __future__ import annotations

def __main__() -> int:
    d: dict[float, str] = {1: "x", "k": "y"}
    return 0
