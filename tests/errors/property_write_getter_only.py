# natpy-test: kind=error expect=error error-stage=check
# summary: assigning to a getter-only @property is rejected at compile time
# exercises: classes-inheritance.md properties (getter-only, write rejected)
# expect-error: no setter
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
    c.age = 5   # getter-only property: no setter
    return 0
