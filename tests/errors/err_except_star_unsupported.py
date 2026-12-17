# natpy-test: kind=error expect=error
# summary: `except*` (exception groups) is rejected (exceptions.md §2)
# expect-error: 'except*' (exception groups) is not supported
from __future__ import annotations

def __main__() -> int:
    try:
        raise ValueError("x")
    except* ValueError:
        return 1
    return 0
