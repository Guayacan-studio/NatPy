# natpy-test: kind=error expect=error
# summary: an unannotated assignment in a class body that is no alias of a method defined above it
# exercises: 01-type-system/classes-inheritance.md §4d
# expect-error: 'f' in the body of class 'A' is not supported
# expect-error: 'g' in the body of class 'A' is not supported
# expect-error: 'late' in the body of class 'A' is not supported
# expect-error: 'k' in the body of class 'A' is not supported: only a method defined above it in the class can be given another name; annotate a value ('k: ClassVar[T] = ...')
# expect-error: '__add__' in the body of class 'A' is not supported
from __future__ import annotations


def outside(x: int) -> int:
    return x


class A:
    k = 3
    f = outside
    g = str.upper
    late = m
    __hash__ = None
    __add__ = outside

    def m(self) -> int:
        return 1


def __main__() -> int:
    return 0
