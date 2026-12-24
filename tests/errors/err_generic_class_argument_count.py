# natpy-test: kind=error expect=error error-stage=resolve
# summary: a generic class written with fewer type arguments than its parameters without a default, or with more than
#   it has, is an error wherever it is written
# exercises: 01-type-system/generics.md §1
# expect-error: 'Pair[...]' expects 2 type argument(s), got 1
# expect-error: 'Pair[...]' expects 2 type argument(s), got 3
# expect-error: 'Keyed[...]' expects 3 type argument(s), got 1
from __future__ import annotations


class Pair[A, B]:
    a: A

    def __init__(self, a: A) -> None:
        self.a = a


class Keyed[A, B, C = int]:
    a: A

    def __init__(self, a: A) -> None:
        self.a = a


def short(p: Pair[int]) -> None:
    pass


def long(p: Pair[int, str, int]) -> None:
    pass


def keyed(k: Keyed[int]) -> None:
    pass


def __main__() -> int:
    return 0
