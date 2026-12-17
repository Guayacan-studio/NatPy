# natpy-test: kind=case expect=run
# summary: a @value_type function/method parameter has no `Final` annotation,
#   so it is an ordinary reassignable Python local -- reassigning it via a
#   `.replace()`-style method (`context = context.replace(...)`) must compile
#   and behave like Python's own rebind-the-name semantics: the caller's own
#   value is never mutated by the callee's local rebind.
# exercises: 01-type-system/value-vs-reference.md §4 (ParamPassing table);
#   04-compiler-internals/refcount-elision.md

from __future__ import annotations

from dataclasses import dataclass
from natpy import value_type

from test_registry import ITestRegistry


@dataclass(frozen=True)
@value_type
class Rect:
    x: int
    y: int
    width: int
    height: int

    def replace(self, width: int, height: int) -> Rect:
        return Rect(self.x, self.y, width, height)


def grow(rect: Rect, extra: int) -> Rect:
    # Plain reassignment of a @value_type parameter with no Final annotation.
    rect = rect.replace(rect.width + extra, rect.height + extra)
    rect = rect.replace(rect.width + extra, rect.height + extra)
    return rect


def test_reassigned_value_type_param_computes_correctly() -> None:
    original: Rect = Rect(0, 0, 10, 20)
    grown: Rect = grow(original, 5)
    assert grown.width == 20
    assert grown.height == 30


def test_reassigning_value_type_param_does_not_mutate_caller() -> None:
    original: Rect = Rect(1, 2, 10, 20)
    grow(original, 100)
    assert original.width == 10
    assert original.height == 20


class Box:
    _width: int

    def __init__(self, rect: Rect) -> None:
        # A method parameter (not just a free-function one) is reassignable too.
        rect = rect.replace(rect.width * 2, rect.height * 2)
        self._width = rect.width

    def stored_width(self) -> int:
        return self._width


def test_reassigned_value_type_param_in_method() -> None:
    b: Box = Box(Rect(0, 0, 3, 4))
    assert b.stored_width() == 6


# A virtual method whose *base* declaration never reassigns its own copy of
# a @value_type parameter, but whose *override* does -- this is the shape
# that actually broke: giving just the override a different (non-const)
# parameter type than the base's declared virtual signature is not a real
# C++ override at all ("marked 'override' but does not override any member
# functions"). The parameter's C++ type must stay identical across the
# whole family; only the override's *body* gets a mutable shadow local.
class Base:
    def process(self, rect: Rect) -> int:
        # Never reassigns `rect` -- this method's own parameter stays a
        # plain `const Rect&`.
        return rect.width


class Derived(Base):
    def process(self, rect: Rect) -> int:
        rect = rect.replace(rect.width + 1, rect.height + 1)
        return rect.width


def test_override_reassigns_where_base_does_not() -> None:
    base: Base = Base()
    derived: Derived = Derived()
    r: Rect = Rect(0, 0, 5, 5)
    assert base.process(r) == 5
    assert derived.process(r) == 6
    # The override's reassignment must not have mutated the shared `r`.
    assert r.width == 5

    polymorphic: Base = derived
    assert polymorphic.process(r) == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_reassigned_value_type_param_computes_correctly,
                              test_reassigned_value_type_param_computes_correctly.__name__)
    registry.add_test_method(test_reassigning_value_type_param_does_not_mutate_caller,
                              test_reassigning_value_type_param_does_not_mutate_caller.__name__)
    registry.add_test_method(test_reassigned_value_type_param_in_method,
                              test_reassigned_value_type_param_in_method.__name__)
    registry.add_test_method(test_override_reassigns_where_base_does_not,
                              test_override_reassigns_where_base_does_not.__name__)
