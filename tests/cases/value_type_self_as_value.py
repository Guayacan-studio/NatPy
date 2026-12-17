# natpy-test: kind=case expect=run
# summary: `self` inside a `@value_type` method used as a first-class VALUE
#   of its own type, not just as the receiver of `.field`/`.method()`:
#   `return self`, `self` as a binop operand (`self - other`), `self` passed
#   as an ordinary by-value argument to another function/constructor, and a
#   plain `x = self` assignment. `self`/`cls` lowers to a raw `this` pointer
#   internally (shared with reference types); every one of these shapes
#   needs an explicit dereference to become the value itself, which is easy
#   to miss since `self.attr`/`self.method()` (the overwhelmingly common
#   case) work correctly off the same raw pointer via `->`.
# exercises: 01-type-system/value-vs-reference.md §1

from __future__ import annotations

from dataclasses import dataclass
from natpy import value_type

from test_registry import ITestRegistry


@value_type
@dataclass(frozen=True)
class V:
    x: float = 0.0

    def identity(self) -> V:
        return self

    def __sub__(self, other: V) -> V:
        return V(self.x - other.x)

    def diff_len(self, other: V) -> float:
        return (self - other).x

    def copy_via_local(self) -> V:
        me: V = self
        return me

    def forwarded(self) -> V:
        return V.from_value(self)

    @staticmethod
    def from_value(v: V) -> V:
        return V(v.x)


def test_return_self() -> None:
    a: V = V(3.0)
    assert a.identity().x == 3.0


def test_self_as_binop_operand() -> None:
    a: V = V(3.0)
    b: V = V(1.0)
    assert a.diff_len(b) == 2.0


def test_self_assigned_to_local() -> None:
    a: V = V(5.0)
    assert a.copy_via_local().x == 5.0


def test_self_passed_as_call_argument() -> None:
    a: V = V(7.0)
    assert a.forwarded().x == 7.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_return_self, test_return_self.__name__)
    registry.add_test_method(test_self_as_binop_operand, test_self_as_binop_operand.__name__)
    registry.add_test_method(test_self_assigned_to_local, test_self_assigned_to_local.__name__)
    registry.add_test_method(test_self_passed_as_call_argument, test_self_passed_as_call_argument.__name__)
