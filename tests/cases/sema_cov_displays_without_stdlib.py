# natpy-test: kind=case expect=check
# natpy-flags: --no-stdlib
# summary: a display whose class the stdlib would declare keeps the type it can have without it
from __future__ import annotations


def shown() -> None:
    print([], {})


def __main__() -> int:
    return 0
