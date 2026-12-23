# natpy-test: kind=error expect=error error-stage=check
# summary: inside a generic body a value of its type parameter is no int, no other parameter and not what a None alone bound
# expect-error: incompatible type: 'T' is not assignable to 'int'
# expect-error: incompatible type: 'T' is not assignable to 'U'
# expect-error: incompatible type: 'T' is not assignable to '_NoneType'
# expect-error: incompatible type: 'int' is not assignable to 'T'
from __future__ import annotations


class Holder[T]:
    f: T | None

    def __init__(self, f: T | None) -> None:
        self.f = f


def g[T, U](a: T, b: U) -> U:
    x: int = a
    h = Holder(None)
    h.f = a
    print(x, h.f is None)
    y: T = 3
    print(y is None)
    return a


def __main__() -> int:
    return 0
