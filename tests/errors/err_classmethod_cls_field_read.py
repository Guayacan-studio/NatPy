# natpy-test: kind=error expect=error
# summary: cls.<instance_field> read inside a @classmethod is rejected -- there is no instance for `cls` to read a field from
# exercises: functions-and-calls.md
# expect-error: cannot read instance attribute
from __future__ import annotations


class Point:
    x: int = 0

    def __init__(self, x: int) -> None:
        self.x = x

    @classmethod
    def make_default(cls) -> Point:
        return Point(cls.x)


def __main__() -> int:
    p: Point = Point.make_default()
    return p.x
