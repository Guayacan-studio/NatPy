# natpy-test: kind=case expect=run
# summary: max()/min()'s single-iterable form gains `key=`/`default=` keyword
#   support (CPython's `min(iterable, *, key=None, default=None)` shape),
#   previously entirely missing -- `max((x for x in c), default=0)` did not
#   compile at all (a real game's grid_panel.py `_max_size` helper and
#   quad_tree_node.py both hand-rolled a manual-loop workaround around this
#   gap; NATPY_MIGRATION.md). Covers: `default=` on a non-empty iterable
#   (unused), `default=` on an empty iterable (returned), a generator
#   expression as the iterable (not just a list/tuple), `key=` alone, and
#   `key=` combined with `default=` on an empty iterable.
# exercises: 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


def negate(x: int) -> int:
    return -x


def word_len(w: str) -> int:
    return len(w)


def test_default_unused_on_nonempty() -> None:
    items: list[int] = [4, 1, 9, 2]
    assert max(items, default=0) == 9
    assert min(items, default=0) == 1


def test_default_used_on_empty() -> None:
    empty: list[int] = []
    assert max(empty, default=0) == 0
    assert min(empty, default=-1) == -1


def test_default_with_genexpr() -> None:
    items: list[int] = [4, 1, 9, 2]
    empty: list[int] = []
    assert max((x * 2 for x in items), default=0) == 18
    assert min((x * 2 for x in items), default=0) == 2
    assert max((x * 2 for x in empty), default=-1) == -1
    assert min((x * 2 for x in empty), default=-1) == -1


def test_genexpr_without_default() -> None:
    items: list[int] = [4, 1, 9, 2]
    assert max(x * 2 for x in items) == 18
    assert min(x * 2 for x in items) == 2


def test_key_only() -> None:
    items: list[int] = [4, 1, 9, 2]
    # `key_fn` must be declared `Callable[...] | None`, not a bare `Callable[...]` -- passing a
    # non-Optional Callable local into `key`'s `Callable[[T], U] | None` parameter fails template
    # argument deduction the same way builtins_sequence.py's `sorted(..., key=...)` call sites
    # already document (a raw std::function doesn't deduce against std::optional<std::function<...>>).
    key_fn: Callable[[int], int] | None = negate
    # negate() flips the ordering: the largest by "negated" value is the smallest original value.
    assert max(items, key=key_fn) == 1
    assert min(items, key=key_fn) == 9


def test_key_on_strings() -> None:
    words: list[str] = ["a", "abc", "ab"]
    len_fn: Callable[[str], int] | None = word_len
    assert max(words, key=len_fn) == "abc"
    assert min(words, key=len_fn) == "a"


def test_key_and_default_on_empty() -> None:
    empty: list[int] = []
    key_fn: Callable[[int], int] | None = negate
    assert max(empty, key=key_fn, default=7) == 7
    assert min(empty, key=key_fn, default=-7) == -7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_default_unused_on_nonempty, test_default_unused_on_nonempty.__name__)
    registry.add_test_method(test_default_used_on_empty, test_default_used_on_empty.__name__)
    registry.add_test_method(test_default_with_genexpr, test_default_with_genexpr.__name__)
    registry.add_test_method(test_genexpr_without_default, test_genexpr_without_default.__name__)
    registry.add_test_method(test_key_only, test_key_only.__name__)
    registry.add_test_method(test_key_on_strings, test_key_on_strings.__name__)
    registry.add_test_method(test_key_and_default_on_empty, test_key_and_default_on_empty.__name__)
