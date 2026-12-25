# natpy-test: kind=case expect=run
# summary: Valid programs whose types come from a corner: empty containers next to each other, isinstance() of functions and of calls
# exercises: 02-runtime-library/collections.md, 01-type-system/runtime-type-info.md
from __future__ import annotations

from collections.abc import Callable

from test_registry import ITestRegistry


def no_items() -> set[int]:
    return set([])


def how_many(items: set[int]) -> int:
    return len(items)


def test_empty_containers() -> None:
    assert frozenset() == frozenset([]) and set([]) == set() and frozenset([]) == frozenset(())
    assert set() == set() and [] == [] and dict() == {} and [] + [] == [] and frozenset() | frozenset() == frozenset()
    assert len(frozenset([])) == 0 and how_many(set([])) == 0 and no_items() == set()
    a: set[int] = set([])
    a.add(1)
    b = set([])
    assert a == {1} and len(b) == 0 and set([]) != {1}


class Counter:
    n: int = 0

    def bump(self) -> None:
        self.n += 1

    def __call__(self) -> int:
        return self.n


def one() -> int:
    return 1


def is_function(f: Callable[[], int]) -> str:
    return f"{isinstance(f, Callable)} {isinstance(f, (int, Callable))} {isinstance(f, int)} {isinstance(f, object)}"


def test_isinstance_of_functions_and_calls() -> None:
    c = Counter()
    assert not isinstance(c.bump(), int) and c.n == 1
    if isinstance(c.bump(), (int, str)):
        c.n = 10
    assert c() == 2
    assert is_function(one) == "True True False True" and is_function(lambda: 2) == "True True False True"
    assert isinstance(one, Callable) and isinstance(lambda: 1, Callable) and not isinstance(None, Callable)
    assert isinstance(c, Callable) and not isinstance(1, Callable) and not isinstance("a", Callable)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_empty_containers, test_empty_containers.__name__)
    registry.add_test_method(test_isinstance_of_functions_and_calls, test_isinstance_of_functions_and_calls.__name__)
