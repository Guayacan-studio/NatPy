# natpy-test: kind=error expect=error error-stage=check
# summary: a generic property descriptor carries its concrete instance type (a
#          `Box[int]`'s descriptor has instance == Box[int]), so passing an
#          `A[str]` instance to its setter is a compile error even when the
#          descriptor is reached through the class attribute `A[int].v`
# exercises: classes-inheritance.md properties (typed descriptor), generics.md
# expect-error: does not match concrete parameter type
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
    s = A[str]("hi")
    A[int].v.fset(s, 5)  # instance param is A[int] at A[int]: A[str] mismatch
    return 0
