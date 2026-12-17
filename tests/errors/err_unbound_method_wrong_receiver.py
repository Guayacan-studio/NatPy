# natpy-test: kind=error expect=error error-stage=check
# summary: the receiver of `Base.method(obj, ...)` must be an instance of Base, and one must be passed at all
# expect-error: needs an instance of 'Shape' as 'obj', not 'Other'
from __future__ import annotations


class Shape:
    def area(self) -> int:
        return 1


class Other:
    pass


def __main__() -> int:
    print(Shape.area(Other()))
    return Shape.area()
