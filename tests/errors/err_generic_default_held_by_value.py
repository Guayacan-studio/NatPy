# natpy-test: kind=error expect=error error-stage=resolve
# summary: a default evaluated once whose type depends on a type parameter is hoisted behind a null handle, which a fixed
#   tuple and a Callable, held by value, do not have
# expect-error: parameter 'pair' has a default that is evaluated once, whose type depends on a type parameter
# expect-error: parameter 'key' has a default that is evaluated once, whose type depends on a type parameter
from __future__ import annotations

from collections.abc import Callable


def constant() -> Callable[[object], int]:
    return lambda _x: 1


def first[T](x: T, pair: tuple[list[T], int] = ([], 1)) -> int:
    return pair[1]


def second[T](x: T, key: Callable[[T], int] = constant()) -> int:
    return key(x)


def __main__() -> int:
    return first(1) + second(1)
