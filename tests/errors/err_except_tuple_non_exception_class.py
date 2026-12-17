# natpy-test: kind=error expect=error error-stage=check
# summary: an `except` tuple naming only classes that do not derive from an exception is a diagnostic of its own (not a class-valued member, which err_except_tuple_non_class.py covers)
# exercises: 02-runtime-library/exceptions.md
# expect-error: an 'except' tuple may only name exception classes
from __future__ import annotations


class Dog:
    pass


class Cat:
    pass


def run(n: int) -> int:
    try:
        return 10 // n
    except (Dog, Cat):
        return 2


def __main__() -> int:
    return run(2)
