# natpy-test: kind=case expect=run
# summary: a walrus (`:=`) used directly in an ordinary `if`/`while` statement's
#   condition -- NOT nested inside a super().__init__() call argument (that
#   shape is covered by walrus_super_init_arg.py) -- assigns the target as a
#   real function-scope local and the whole NamedExpr evaluates to the
#   assigned value, exactly like real Python's walrus.
# exercises: 03-semantics/control-flow.md (walrus/NamedExpr in a general
#   expression position, not just a super().__init__() argument)

from __future__ import annotations

from test_registry import ITestRegistry


def compute_value(x: int) -> int | None:
    if x > 0:
        return x * 2
    return None


def try_double(x: int) -> int:
    if (val := compute_value(x)) is not None:
        return val
    return -1


class Counter:
    items: list[int]
    idx: int

    def __init__(self, items: list[int]) -> None:
        self.items = items
        self.idx = 0

    def next(self) -> int | None:
        if self.idx >= len(self.items):
            return None
        value = self.items[self.idx]
        self.idx += 1
        return value


def sum_all(items: list[int]) -> int:
    counter = Counter(items)
    total = 0
    while (val := counter.next()) is not None:
        total += val
    return total


def count_positive(items: list[int]) -> int:
    # A non-nullable, non-Optional walrus target (`int`, default-constructible) exercised
    # directly in an `if` condition -- distinct code path from the nullable-target case above
    # (hoist_walrus_targets's plain-declaration branch, not the deferred-optional one).
    total = 0
    for item in items:
        if (doubled := item * 2) > 0:
            total += doubled
    return total


def first_over_threshold(items: list[int], threshold: int) -> int:
    # Nested walrus: the outer `while` condition's own walrus target is read again inside the
    # loop body after the loop exits (Python's walrus leaks into the enclosing function scope).
    counter = Counter(items)
    result = -1
    while (val := counter.next()) is not None:
        if val > threshold:
            result = val
            break
    return result


def test_walrus_if_present() -> None:
    assert try_double(5) == 10


def test_walrus_if_absent() -> None:
    assert try_double(-1) == -1


def test_walrus_while_sums_all_items() -> None:
    assert sum_all([1, 2, 3, 4]) == 10


def test_walrus_while_empty() -> None:
    assert sum_all([]) == 0


def test_walrus_if_nonnullable_target() -> None:
    assert count_positive([1, -2, 3]) == 8


def test_walrus_while_target_survives_loop() -> None:
    assert first_over_threshold([1, 2, 3, 10, 4], 5) == 10


def test_walrus_while_no_match() -> None:
    assert first_over_threshold([1, 2, 3], 100) == -1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_walrus_if_present, test_walrus_if_present.__name__)
    registry.add_test_method(test_walrus_if_absent, test_walrus_if_absent.__name__)
    registry.add_test_method(test_walrus_while_sums_all_items, test_walrus_while_sums_all_items.__name__)
    registry.add_test_method(test_walrus_while_empty, test_walrus_while_empty.__name__)
    registry.add_test_method(test_walrus_if_nonnullable_target, test_walrus_if_nonnullable_target.__name__)
    registry.add_test_method(test_walrus_while_target_survives_loop, test_walrus_while_target_survives_loop.__name__)
    registry.add_test_method(test_walrus_while_no_match, test_walrus_while_no_match.__name__)
