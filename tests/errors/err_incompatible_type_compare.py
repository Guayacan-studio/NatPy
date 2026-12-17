# natpy-test: kind=error expect=error error-stage=check
# summary: comparing two reference-class instances with no subtype relation with == is a compile-time error
# expect-error: incompatible
from __future__ import annotations

class Point:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

class Tag:
    pass

p: Point = Point(1)
t: Tag = Tag()
result: bool = p == t
