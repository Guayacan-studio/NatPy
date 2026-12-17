# natpy-test: kind=case expect=run
# summary: `@__opaque_body__` leaves a generic body unchecked against its own type parameters,
#   deferring to the C++ instantiation -- the escape hatch for a constraint that has no spelling
# exercises: 04-compiler-internals/cpp-glue.md, 01-type-system/generics.md §3
from __future__ import annotations
from natpy import __opaque_body__
from test_registry import ITestRegistry


# `value` is compared against numeric bounds, which no bound or protocol states: "T is a type
# whose values can be compared with an int literal" is not expressible. Every instantiation
# below is numeric, so the C++ template compiles.
@__opaque_body__
def ogb__in_byte_range[T](value: T) -> bool:
    if value < 0:
        return False
    if value > 255:
        return False
    return True


class ogb__Clamp[T]:
    lo: T
    hi: T

    def __init__(self, lo: T, hi: T) -> None:
        self.lo = lo
        self.hi = hi

    @__opaque_body__
    def clamp(self, value: T) -> T:
        if value < self.lo:
            return self.lo
        if value > self.hi:
            return self.hi
        return value


def test_ogb_free_function() -> None:
    assert ogb__in_byte_range(12)
    assert not ogb__in_byte_range(-1)
    assert not ogb__in_byte_range(300)
    assert ogb__in_byte_range(1.5)


def test_ogb_method() -> None:
    ints = ogb__Clamp[int](0, 10)
    assert ints.clamp(5) == 5
    assert ints.clamp(-3) == 0
    assert ints.clamp(99) == 10
    floats = ogb__Clamp[float](0.0, 1.0)
    assert floats.clamp(0.5) == 0.5
    assert floats.clamp(2.0) == 1.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_ogb_free_function, test_ogb_free_function.__name__)
    registry.add_test_method(test_ogb_method, test_ogb_method.__name__)
