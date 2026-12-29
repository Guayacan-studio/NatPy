# natpy-test: kind=case expect=run
# summary: a generic builtin infers its type parameter from a range, a key lambda, another generic call or a generator of
#          lists; with `key=` the items themselves need no ordering; any() stops at the first true item of a generator
# exercises: 01-type-system/generics.md, 03-semantics/generic-variance.md §10.1, 05-stdlib/builtins.md §3
from __future__ import annotations

from typing import Iterator

from test_registry import ITestRegistry


class gci_Task:
    name: str
    prio: int

    def __init__(self, name: str, prio: int) -> None:
        self.name = name
        self.prio = prio


def gci_largest(a: list[float], lo: int) -> int:
    return max(range(lo, len(a)), key=lambda r: abs(a[r]))


def gci_chunks(xs: list[str], n: int) -> Iterator[list[str]]:
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def gci_seen(log: list[int], x: int) -> int:
    log.append(x)
    return x


def test_gci_range_with_key() -> None:
    assert gci_largest([1.0, -5.0, 3.0], 0) == 1
    assert sorted(range(6), key=lambda x: (x % 3, -x)) == [3, 0, 4, 1, 5, 2]
    assert list(map(lambda x: x * x, filter(lambda x: x % 3 == 0, range(20)))) == [0, 9, 36, 81, 144, 225, 324]


def test_gci_key_orders_unordered_items() -> None:
    tasks = [gci_Task("a", 1), gci_Task("b", 5), gci_Task("c", 5)]
    assert max(tasks, key=lambda t: (t.prio, t.name < "c")).name == "b"


def test_gci_list_of_generated_lists() -> None:
    assert list(gci_chunks(list("abcdefgh"), 3)) == [["a", "b", "c"], ["d", "e", "f"], ["g", "h"]]


def test_gci_zip_of_three() -> None:
    assert list(zip([1, 2], "ab", [True, False])) == [(1, "a", True), (2, "b", False)]


def test_gci_any_stops_early() -> None:
    log: list[int] = []
    assert any(gci_seen(log, k) > 1 for k in range(5))
    assert log == [0, 1, 2]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_gci_range_with_key, test_gci_range_with_key.__name__)
    registry.add_test_method(test_gci_key_orders_unordered_items, test_gci_key_orders_unordered_items.__name__)
    registry.add_test_method(test_gci_list_of_generated_lists, test_gci_list_of_generated_lists.__name__)
    registry.add_test_method(test_gci_zip_of_three, test_gci_zip_of_three.__name__)
    registry.add_test_method(test_gci_any_stops_early, test_gci_any_stops_early.__name__)
