# natpy-test: kind=case expect=run
# summary: 9387f61's and-chain narrowing only worked by accident for a NullableRef<T> receiver
#   (unchecked `->` regardless of narrowing state) -- it hits a hard C++ compile error for a
#   `@value_type`'s std::optional<T> representation, which has no `->`/`.` passthrough at all,
#   because the codegen shadow decl (maybe_emit_narrowing) only ever ran for the if-BODY, never
#   for a LATER conjunct's own attribute access within the same compound `if` condition. Mirrors
#   a real game's real framework_element.py `measure()` guard (a `MeasureContext | None` field,
#   `MeasureContext` a real `@value_type`).
# exercises: 02-type-system/memory-model.md, 03-semantics/control-flow.md

from __future__ import annotations
from natpy import value_type
from dataclasses import dataclass
from test_registry import ITestRegistry


@value_type
@dataclass(frozen=True)
class Size:
    w: int = 0
    h: int = 0


class Ctx:
    invalid: bool
    last: Size | None

    def __init__(self, invalid: bool, last: Size | None) -> None:
        self.invalid = invalid
        self.last = last

    # The exact a real game `measure()` guard shape: a leading unrelated conjunct, then the
    # `is not None` check, then a member access on the narrowed name -- all three conjuncts of
    # one compound `if`, and `last` (via `last_context`) is a nullable `@value_type`.
    def check(self, current: Size) -> bool:
        last_context = self.last
        if not self.invalid and last_context is not None and last_context.w == current.w:
            return True
        return False


def two_conjunct_match(last: Size | None, other: Size) -> bool:
    # A bare `is not None` check joined with a member access on the SAME name later in the same
    # `and` chain, with no leading unrelated conjunct -- the minimal shape that still needs the
    # fix (only two conjuncts, so the narrowed name is established by the very first one).
    if last is not None and last.w == other.w:
        return True
    return False


def test_three_conjunct_match() -> None:
    ctx = Ctx(False, Size(5, 5))
    assert ctx.check(Size(5, 9)) == True
    assert ctx.check(Size(9, 9)) == False


def test_three_conjunct_invalid_short_circuits() -> None:
    ctx = Ctx(True, Size(5, 5))
    assert ctx.check(Size(5, 9)) == False


def test_three_conjunct_none_short_circuits() -> None:
    ctx = Ctx(False, None)
    assert ctx.check(Size(5, 9)) == False


def test_two_conjunct_match() -> None:
    s = Size(3, 4)
    assert two_conjunct_match(s, Size(3, 9)) == True
    assert two_conjunct_match(s, Size(7, 9)) == False
    assert two_conjunct_match(None, s) == False


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_three_conjunct_match, test_three_conjunct_match.__name__)
    registry.add_test_method(test_three_conjunct_invalid_short_circuits, test_three_conjunct_invalid_short_circuits.__name__)
    registry.add_test_method(test_three_conjunct_none_short_circuits, test_three_conjunct_none_short_circuits.__name__)
    registry.add_test_method(test_two_conjunct_match, test_two_conjunct_match.__name__)
