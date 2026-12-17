# natpy-test: kind=case expect=run
# summary: self/cls are positional (like CPython), not reserved names -- a receiver spelled differently still binds correctly, including cls(...) construction inside a classmethod
# exercises: functions-and-calls.md
from __future__ import annotations
from test_registry import ITestRegistry


class Point:
    x: int
    y: int

    def __init__(this, x: int, y: int) -> None:
        this.x = x
        this.y = y

    def total(this) -> int:
        return this.x + this.y

    def scaled(this, factor: int) -> int:
        return this.total() * factor

    @classmethod
    def origin(klass) -> Point:
        return klass(0, 0)

    @classmethod
    def unit(klass) -> Point:
        return klass(1, 1)

    @classmethod
    def doubled_unit(klass) -> Point:
        # One classmethod calling another through `cls`/`klass`: this lowers
        # to a static `Point::unit()` call, not `this->unit()` (there is no
        # `this` in a classmethod's C++ lowering).
        u: Point = klass.unit()
        return klass(u.x * 2, u.y * 2)


def test_non_conventional_receiver_names() -> None:
    p: Point = Point(3, 4)
    assert p.total() == 7
    assert p.scaled(2) == 14

    o: Point = Point.origin()
    assert o.total() == 0

    u: Point = Point.unit()
    assert u.total() == 2

    d: Point = Point.doubled_unit()
    assert d.total() == 4


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_non_conventional_receiver_names, test_non_conventional_receiver_names.__name__)
