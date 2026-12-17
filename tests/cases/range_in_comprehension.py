# natpy-test: kind=case expect=run
# summary: `range(n)` used directly as a comprehension's own `for`-clause generator -- formerly
#   known-gaps.md #6. An ordinary `for i in range(n):` statement already had a dedicated fast
#   path (`is_range_ctor_call`, emit_source.cpp's emit_for_range) that lowers to a real C++
#   counting loop instead of dispatching through the general Iterable[T] protocol machinery;
#   emit_comprehension_loops never applied that same fast path to its own generator clause, so
#   `range(n)` there fell through to the general branch and failed to compile outright. Matches
#   a real game's grid_panel.py bucket-prefill (`[list() for _ in range(n_rows)]`), which had been
#   rewritten to an explicit `while k < n_rows: ...; k += 1` fill loop to avoid this. Covers list/
#   set/dict comprehensions, both a discarded loop variable (the real-game shape) and one actually
#   used in the comprehension body (the more general shape the fix has to handle too).
from __future__ import annotations
from test_registry import ITestRegistry


def build_buckets(n: int) -> list[list[int]]:
    # `list[int]()` (explicit type argument), not bare `list()`: a bare no-arg `list()` call
    # whose element type must come from its usage context (append/comprehension-elt target) is a
    # separate, unrelated, still-open gap (confirmed standalone, without any range()/comprehension
    # involved at all -- plain `result.append(list())` inside an ordinary `for _ in range(n):`
    # loop over a `list[list[int]]` local already fails the same way) -- not this fixture's
    # concern, which is purely about range()'s OWN generator-clause dispatch.
    return [list[int]() for _ in range(n)]


def doubled(n: int) -> list[int]:
    return [i * 2 for i in range(n)]


def squares_set(n: int) -> set[int]:
    return {i * i for i in range(n)}


def index_to_square(n: int) -> dict[int, int]:
    return {i: i * i for i in range(n)}


def stepped_range_used(start: int, stop: int, step: int) -> list[int]:
    return [i for i in range(start, stop, step)]


def test_range_in_comprehension_discarded_var() -> None:
    buckets = build_buckets(3)
    assert len(buckets) == 3
    for b in buckets:
        assert len(b) == 0
    buckets[0].append(1)
    assert len(buckets[1]) == 0


def test_range_in_comprehension_used_var() -> None:
    result = doubled(5)
    assert result == [0, 2, 4, 6, 8]
    assert len(doubled(0)) == 0


def test_range_in_comprehension_set() -> None:
    # Checked via len()/membership, not `==` against a set literal: set.__eq__ is a separate,
    # unrelated, still-open gap (confirmed standalone -- even two set literals built identically,
    # with no range()/comprehension involved at all, compare unequal via `==`) -- not this
    # fixture's concern.
    result = squares_set(4)
    assert len(result) == 4
    assert 0 in result and 1 in result and 4 in result and 9 in result
    assert 2 not in result and 3 not in result


def test_range_in_comprehension_dict() -> None:
    # Same reasoning as the set case above: dict.__eq__ has the same unrelated gap, so this
    # checks contents via len()/indexing instead of `==` against a dict literal.
    result = index_to_square(4)
    assert len(result) == 4
    assert result[0] == 0
    assert result[1] == 1
    assert result[2] == 4
    assert result[3] == 9


def test_range_in_comprehension_start_stop_step() -> None:
    assert stepped_range_used(1, 10, 2) == [1, 3, 5, 7, 9]
    assert stepped_range_used(10, 1, -3) == [10, 7, 4]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_range_in_comprehension_discarded_var,
                              test_range_in_comprehension_discarded_var.__name__)
    registry.add_test_method(test_range_in_comprehension_used_var,
                              test_range_in_comprehension_used_var.__name__)
    registry.add_test_method(test_range_in_comprehension_set,
                              test_range_in_comprehension_set.__name__)
    registry.add_test_method(test_range_in_comprehension_dict,
                              test_range_in_comprehension_dict.__name__)
    registry.add_test_method(test_range_in_comprehension_start_stop_step,
                              test_range_in_comprehension_start_stop_step.__name__)
