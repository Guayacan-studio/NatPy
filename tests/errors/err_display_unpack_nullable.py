# natpy-test: kind=error expect=error error-stage=check
# summary: `*x` in a display over a possibly-None value is a compile-time error (CPython raises TypeError)
# expect-error: cannot unpack a possibly-None value
from __future__ import annotations


def extend(xs: list[int] | None) -> list[int]:
    return [0, *xs]


def __main__() -> int:
    return len(extend([1]))
