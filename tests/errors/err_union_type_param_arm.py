# natpy-test: kind=error expect=error error-stage=resolve
# summary: a union arm may not be a type parameter -- it can never be expanded
#   into a concrete C++ overload arm (unions.md)
# expect-error: cannot expand over a type parameter
from __future__ import annotations


class Box[T]:
    def put(self, value: T | str) -> None:
        pass


def __main__() -> int:
    b: Box[int] = Box()
    b.put(1)
    return 0