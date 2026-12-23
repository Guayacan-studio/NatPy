# natpy-test: kind=error expect=error
# summary: a module-level `if` that selects no import is reported as code at module top level, not as a late import
# exercises: 03-semantics/modules.md §6
# expect-error: 'if __name__ == ...' is not allowed at module top level
# expect-error: 'if' is not allowed at module top level
from __future__ import annotations

LIMIT: int = 3

if LIMIT > 2:
    print("big")


def __main__() -> int:
    return 0


if __name__ == "__main__":
    __main__()
