# natpy-test: kind=error expect=error
# summary: a set literal cannot fill a dict slot
# expect-error: cannot fill a 'dict' slot
from __future__ import annotations


def __main__() -> int:
    counts: dict[str, int] = {1, 2}
    return len(counts)
