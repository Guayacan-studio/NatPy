# natpy-test: kind=error expect=error error-stage=check
# summary: augmented assignment to a getter-only @property is rejected (it writes back through a
#          setter that does not exist)
# exercises: classes-inheritance.md §7
# expect-error: property 'age' has no setter
from __future__ import annotations


class MyClass:
    _age: int

    def __init__(self) -> None:
        self._age = 0

    @property
    def age(self) -> int:
        return self._age


def __main__() -> int:
    c = MyClass()
    c.age += 1  # getter-only property: no setter to write the sum back through
    return 0
