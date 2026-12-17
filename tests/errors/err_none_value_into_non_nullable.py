# natpy-test: kind=error expect=error error-stage=check
# summary: the value of a `-> None` call is None, so it fits only a nullable slot: into an `int`, an `object` (not
#   nullable in NatPy) or a non-nullable return it is the same check error as the literal `None`, whether it is
#   assigned, passed, returned, one branch of a ternary, a tuple slot, or a generic class's constructor parameter
#   `T` (which the literal cannot fill either)
# exercises: 01-type-system/nullability.md
# expect-error: cannot assign None to a value of type 'int': its type is not nullable here
# expect-error: cannot assign None to a value of type 'object': its type is not nullable here
# expect-error: cannot assign None to a value of type 'T': its type is not nullable here

from __future__ import annotations


def side() -> None:
    pass


def ti(x: int) -> int:
    return x


def as_int() -> int:
    return side()


def as_object() -> object:
    return side()


def branch(c: bool) -> int:
    return side() if c else 3


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


def __main__() -> int:
    b: Box[int | None] = Box[int | None](side())
    t: tuple[int, str] = (side(), "a")
    z: int = side()
    o: object = side()
    print(ti(side()), z, o, as_int(), as_object(), branch(True), b.v, t)
    return 0
