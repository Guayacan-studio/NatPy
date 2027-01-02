# natpy-test: kind=error expect=error error-stage=check
# summary: an `except` clause naming something that is not an exception class, a CPython builtin exception NatPy does not provide (as a handler, a raise, a value), and `None` collected into a non-nullable `*args: object` (a `with` whose `__exit__(self, *args: object)` gets three) are compile errors, never C++ ones
# expect-error: an 'except' clause may only name an exception class (exceptions.md §2)
# expect-error: 'KeyboardInterrupt' is not supported by NatPy: there is no BaseException hierarchy
# expect-error: 'ConnectionError' is not supported by NatPy: this OSError subclass is not provided: catch OSError
# expect-error: cannot assign None to a value of type 'object': its type is not nullable here
from __future__ import annotations


class Plain:
    pass


class Loose:
    def __enter__(self) -> Loose:
        return self

    def __exit__(self, *args: object) -> None:
        pass


def count(*items: object) -> int:
    return len(items)


def handlers() -> int:
    try:
        return 1
    except Plain:
        return 2


def raises() -> None:
    raise KeyboardInterrupt()


def value() -> object:
    return ConnectionError


def collected() -> int:
    return count(1, None)


def with_variadic() -> None:
    with Loose():
        pass


def __main__() -> int:
    return 0
