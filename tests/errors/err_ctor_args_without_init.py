# natpy-test: kind=error expect=error error-stage=check
# summary: a class whose hierarchy declares no `__init__` (and is not a @dataclass) is constructed by its
#   argument-less storage constructor alone, so passing it any argument -- by keyword, by position, through an
#   `__init__`-less subclass, to a @final class, or through a Callable value of the class -- is a check error,
#   as it is CPython's `TypeError: A() takes no arguments`
# exercises: 01-type-system/classes-inheritance.md §4a, 03-semantics/functions-and-calls.md §10a
# expect-error: 'A()' takes no arguments
# expect-error: 'B()' takes no arguments
# expect-error: 'Sub()' takes no arguments
# expect-error: 'Sealed()' takes no arguments
# expect-error: 'Made()' takes no arguments
from __future__ import annotations

from typing import Callable, final


class A:
    a: int


class B:
    a: int


class Base:
    pass


class Sub(Base):
    a: int


@final
class Sealed:
    a: int


class Made:
    a: int


def __main__() -> int:
    A(a=2)
    B(1)
    Sub(a=3)
    Sealed(4)
    make: Callable[[int], Made] = Made
    return make(5).a
