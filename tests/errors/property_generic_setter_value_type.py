# natpy-test: kind=error expect=error error-stage=check
# summary: a generic property descriptor carries its concrete value type (a
#          `Box[int]`'s descriptor has V == int), so passing a `str` as the
#          setter's value is a compile error even though the descriptor is
#          reached through `type(...).v`
# exercises: classes-inheritance.md properties (typed descriptor), generics.md
# expect-error: incompatible type: 'str' is not assignable to 'int'
from __future__ import annotations

class A[T]:
    _v: T

    def __init__(self, v: T) -> None:
        self._v = v

    @property
    def v(self) -> T:
        return self._v

    @v.setter
    def v(self, value: T) -> None:
        self._v = value

def __main__() -> int:
    a = A[int](1)
    type(a).v.fset(a, "x")  # value param is int at A[int]: str mismatch
    return 0
