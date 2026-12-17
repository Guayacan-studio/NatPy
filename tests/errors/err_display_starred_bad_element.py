# natpy-test: kind=error expect=error error-stage=check
# summary: a starred entry contributes its source's element type: str entries cannot fill list[float]
# expect-error: incompatible type
from __future__ import annotations

def __main__() -> int:
    words: list[str] = ["a"]
    xs: list[float] = [1, *words]
    return 0
