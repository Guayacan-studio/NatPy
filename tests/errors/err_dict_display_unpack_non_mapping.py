# natpy-test: kind=error expect=error error-stage=check
# summary: `**x` in a dict display over a non-mapping (a list) is a compile-time error
# expect-error: with '**' in a dict display: expected a mapping
from __future__ import annotations


def __main__() -> int:
    pairs: list[int] = [1, 2]
    d = {"a": 1, **pairs}
    return len(d)
