# natpy-test: kind=error expect=error error-stage=check
# summary: a returned display is vetted against the return type's element slot
# expect-error: incompatible type
from __future__ import annotations

def make() -> dict[str, float]:
    return {"a": "x"}


def __main__() -> int:
    make()
    return 0
