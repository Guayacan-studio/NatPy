# natpy-test: kind=error expect=error error-stage=check
# summary: a run-time `issubclass` takes `type` values only -- an instance, an int, a `type | None`, a classmethod's `cls` and `BaseException` (an `except` target only) are rejected
# expect-error: issubclass()'s first argument must be a class or a 'type'-typed value
# expect-error: issubclass()'s second argument must be a class or a 'type'-typed value
# expect-error: issubclass() cannot test a classmethod's 'cls'
# expect-error: 'BaseException' is only an 'except' target in NatPy
from __future__ import annotations


class Animal:
    @classmethod
    def is_animal(cls, other: type) -> bool:
        return issubclass(cls, other)


def base_value() -> bool:
    return issubclass(ValueError, BaseException)


def f(maybe: type | None) -> bool:
    a = Animal()
    return issubclass(a, Animal) or issubclass(Animal, 3) or issubclass(Animal, maybe)


def __main__() -> int:
    return 0 if f(None) else 1
