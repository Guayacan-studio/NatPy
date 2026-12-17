# natpy-test: kind=error expect=error error-stage=check
# summary: `obj.p OP= v` on a @property writes the operator's result back through the setter, so
#          that result is checked against the setter's value type: a `__add__` returning
#          `Vec | None` cannot flow into a setter taking a non-nullable `Vec`
# exercises: classes-inheritance.md §7, operators-dunders.md
# expect-error: value may be None
from __future__ import annotations


class Vec:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def __add__(self, other: Vec) -> Vec | None:
        return Vec(self.x + other.x) if other.x != 0 else None


class Body:
    _pos: Vec

    def __init__(self) -> None:
        self._pos = Vec(0)

    @property
    def pos(self) -> Vec:
        return self._pos

    @pos.setter
    def pos(self, value: Vec) -> None:
        self._pos = value


def __main__() -> int:
    b = Body()
    b.pos += Vec(1)  # `Vec | None` result into the setter's non-nullable `Vec`
    return 0
