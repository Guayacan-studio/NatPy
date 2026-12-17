# natpy-test: kind=error expect=error error-stage=check
# summary: a @<name>.setter must accept the assigned value: one declaring only `self` can never be
#          called by `obj.p = v`
# exercises: classes-inheritance.md §7
# expect-error: setter must take a value parameter
from __future__ import annotations


class MyClass:
    _age: int

    def __init__(self) -> None:
        self._age = 0

    @property
    def age(self) -> int:
        return self._age

    @age.setter
    def age(self) -> None:
        self._age = 0


def __main__() -> int:
    c = MyClass()
    return c.age
