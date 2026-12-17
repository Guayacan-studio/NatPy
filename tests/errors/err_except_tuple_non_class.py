# natpy-test: kind=error expect=error error-stage=check
# summary: an `except` tuple member that is a value (`n`) or a value type (`int`) is a diagnostic, not a C++ catch of the wrong type; a user class that is not an exception is err_except_tuple_non_exception_class.py
# exercises: 02-runtime-library/exceptions.md
# expect-error: an 'except' tuple may only name exception classes
from __future__ import annotations


def run(n: int) -> int:
    try:
        return 10 // n
    except (ZeroDivisionError, n):
        return 0
    except (ValueError, int):
        return 1


def __main__() -> int:
    return run(2)
