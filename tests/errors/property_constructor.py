# natpy-test: kind=error expect=error error-stage=check
# summary: property(...) constructor syntax is rejected; use the @property decorator
# exercises: classes-inheritance.md properties, builtins.py property/Property
# expect-error: Property(...) constructor syntax is not supported; use the @property decorator
from __future__ import annotations

class MyClass:
    _age: int

    def __init__(self) -> None:
        self._age = 0

    def age(self) -> int:
        return self._age

def __main__() -> int:
    x = property(MyClass.age)
    return 0
