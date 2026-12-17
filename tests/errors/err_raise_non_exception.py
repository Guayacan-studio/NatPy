# natpy-test: kind=error expect=error error-stage=check
# summary: raising a value that is not an exception (an int, a non-exception class) is a check-stage diagnostic, not invalid C++
# expect-error: must derive from BaseException
from __future__ import annotations


class NotAnError:
    pass


def f(k: int) -> None:
    if k == 0:
        raise NotAnError
    raise 5


def __main__() -> int:
    f(1)
    return 0
