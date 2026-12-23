# natpy-test: kind=error expect=error error-stage=resolve
# summary: two unrelated bases whose members of one name an object cannot have both (classes-inheritance.md §1b)
# expect-error: class 'Returns' has 'size' from both 'AS' and 'B', and they take the same arguments and return different types ('int' and 'str')
# expect-error: class 'Takes' has 'put' from both 'A' and 'BP', and the first takes no parameter for 'y'
# expect-error: class 'Kinds' has 'make' from both 'A' and 'C', and one is an instance method and the other a static or class method
# expect-error: class 'Constants' has the attribute 'LIMIT' from both 'C' and 'D'
# expect-error: class 'Mixed' has the attribute 'name' from both 'Field' and 'Prop'
from __future__ import annotations

from typing import Final


class A:
    def make(self) -> int:
        return 1

    def put(self, x: int) -> int:
        return x


class AS(A):
    def size(self) -> int:
        return 1


class B:
    def size(self) -> str:
        return "b"


class BP:
    def put(self, x: int, y: int) -> int:
        return y


class C:
    LIMIT: Final[int] = 1

    @staticmethod
    def make() -> int:
        return 2


class D:
    LIMIT: Final[int] = 2


class Returns(AS, B):
    pass


class Takes(A, BP):
    pass


class Kinds(A, C):
    pass


class Constants(C, D):
    pass


class Field:
    name: str = "field"


class Prop:
    @property
    def name(self) -> str:
        return "prop"


class Mixed(Field, Prop):
    pass


def __main__() -> int:
    return 0
