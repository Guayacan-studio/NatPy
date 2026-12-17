# natpy-test: kind=error expect=error error-stage=check
# summary: a ** entry contributes its mapping's value type: str values cannot fill dict[str, float]
# expect-error: incompatible type
from __future__ import annotations

def __main__() -> int:
    m: dict[str, str] = {"a": "x"}
    d: dict[str, float] = {**m}
    return 0
