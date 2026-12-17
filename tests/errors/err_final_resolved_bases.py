# natpy-test: kind=error expect=error
# summary: @final is enforced on resolved bases -- a subscripted generic base and a @final method
#   overridden two levels below its declaring class are rejected like a bare direct base
# expect-error: class 'IntBox' cannot inherit from 'Box', which is marked @final
# expect-error: class 'C' overrides method 'f', which is marked @final on base class 'A'
from __future__ import annotations

from typing import final


@final
class Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value


class IntBox(Box[int]):
    pass


class A:
    @final
    def f(self) -> int:
        return 1


class B(A):
    pass


class C(B):
    def f(self) -> int:
        return 2
