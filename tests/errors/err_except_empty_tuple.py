# natpy-test: kind=error expect=error error-stage=check
# summary: `except ():` catches nothing and would leave a try with no handler, so it is rejected
# exercises: 02-runtime-library/exceptions.md
# expect-error: an empty 'except ()' tuple catches nothing
from __future__ import annotations


def run(n: int) -> int:
    try:
        return 10 // n
    except ():
        return 0


def __main__() -> int:
    return run(2)
