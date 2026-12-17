# natpy-test: kind=case expect=run
# summary: flow narrowing threads across a left-to-right `and`-chain within one compound `if`
#   condition (mypy/pyright/TypeScript-style short-circuit narrowing) -- a 2-conjunct chain, a
#   3-conjunct chain matching a real game's real `_last_measure_context` guard shape, and a chain
#   with an intervening call between the `is not None` check and the narrowed member access
# exercises: 02-type-system/memory-model.md, 03-semantics/control-flow.md

from __future__ import annotations
from test_registry import ITestRegistry


class Size:
    w: int
    h: int

    def __init__(self, w: int, h: int) -> None:
        self.w = w
        self.h = h


def two_conjunct_match(last: Size | None, other: Size) -> bool:
    # A bare `is not None` check joined with a member access on the SAME name later in the
    # same `and` chain: the second conjunct must see `last` narrowed to `Size`, not `Size | None`.
    if last is not None and last.w == other.w:
        return True
    return False


class MeasureContext:
    invalid_measurement: bool
    last_context: Size | None

    def __init__(self, invalid_measurement: bool, last_context: Size | None) -> None:
        self.invalid_measurement = invalid_measurement
        self.last_context = last_context

    # The exact a real game `_last_measure_context` guard shape (NATPY_MIGRATION.md's documented
    # and-chain-narrowing gap): a leading unrelated conjunct, then the `is not None` check, then
    # a member access on the narrowed name -- all three conjuncts of one compound `if`.
    def matches(self, other: Size) -> bool:
        last_context = self.last_context
        if (
            not self.invalid_measurement
            and last_context is not None
            and last_context.w == other.w
        ):
            return last_context.h == other.h
        return False


_call_count: list[int] = [0]


def _side_effecting_true() -> bool:
    _call_count[0] = _call_count[0] + 1
    return True


def call_between_check_and_use(x: Size | None) -> int:
    # An intervening call between the `is not None` conjunct and the narrowed member access: `x`
    # is a plain local, so an unrelated call can't reassign it out from under this chain -- the
    # narrowing must still hold for the third conjunct, and this must not crash or misbehave.
    if x is not None and _side_effecting_true() and x.w > 0:
        return x.w
    return -1


def test_two_conjunct_match() -> None:
    s = Size(3, 4)
    assert two_conjunct_match(s, Size(3, 9)) == True
    assert two_conjunct_match(s, Size(7, 9)) == False
    assert two_conjunct_match(None, s) == False


def test_three_conjunct_game_shape() -> None:
    s = Size(5, 6)
    ctx = MeasureContext(False, s)
    assert ctx.matches(Size(5, 6)) == True
    assert ctx.matches(Size(5, 1)) == False
    assert ctx.matches(Size(9, 6)) == False
    invalid_ctx = MeasureContext(True, s)
    assert invalid_ctx.matches(Size(5, 6)) == False
    empty_ctx = MeasureContext(False, None)
    assert empty_ctx.matches(Size(5, 6)) == False


def test_call_between_check_and_use() -> None:
    _call_count[0] = 0
    assert call_between_check_and_use(Size(2, 2)) == 2
    assert _call_count[0] == 1
    assert call_between_check_and_use(None) == -1
    # Short-circuited before the call: `_side_effecting_true` never ran for the None case.
    assert _call_count[0] == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_two_conjunct_match, test_two_conjunct_match.__name__)
    registry.add_test_method(test_three_conjunct_game_shape, test_three_conjunct_game_shape.__name__)
    registry.add_test_method(test_call_between_check_and_use, test_call_between_check_and_use.__name__)
