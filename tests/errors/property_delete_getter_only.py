# natpy-test: kind=error expect=error error-stage=check
# summary: deleting a getter-only @property (no deleter) is rejected at
#          compile time
# exercises: classes-inheritance.md properties (getter-only, delete rejected)
# expect-error: has no deleter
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
    del c.age   # getter-only property: no deleter
    return 0
