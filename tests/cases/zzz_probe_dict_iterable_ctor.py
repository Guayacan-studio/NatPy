# natpy-test: kind=case expect=run
# summary: probe for dict[K, V](iterable_of_pairs) construction -- confirms dict.__init__'s new
#   optional-iterable parameter (mirroring list[T]/set[T].__init__) works end to end, and that
#   dict(mapping) copies a mapping's entries, its keys being tuples included.
from __future__ import annotations
from collections import OrderedDict
from typing import Mapping
from test_registry import ITestRegistry


def test_dict_from_items() -> None:
    src: dict[str, int] = {"a": 1, "b": 2}
    d: dict[str, int] = dict(src.items())
    assert d["a"] == 1
    assert d["b"] == 2
    assert len(d) == 2


def test_dict_from_pairs_list() -> None:
    pairs: list[tuple[str, int]] = [("x", 10), ("y", 20)]
    d: dict[str, int] = dict(pairs)
    assert d["x"] == 10
    assert d["y"] == 20


def as_mapping(d: Mapping[str, int]) -> dict[str, int]:
    return dict(d)


def count_objects(d: dict[str, object]) -> int:
    return len(d)


class Holder[K, V]:
    entries: dict[K, V]

    def __init__(self, entries: dict[K, V]) -> None:
        self.entries = dict(entries)


def test_dict_from_mapping() -> None:
    src: dict[str, int] = {"a": 1, "b": 2}
    d = dict(src)
    d["a"] = 9
    assert src["a"] == 1 and d["a"] == 9 and len(d) == 2 and dict(src) == src and dict(src) is not src
    pairs: dict[tuple[str, int], int] = {("x", 1): 1, ("y", 2): 2}
    copied: dict[tuple[str, int], int] = dict(pairs)
    assert copied == pairs and copied[("x", 1)] == 1
    ordered: OrderedDict[str, int] = OrderedDict()
    ordered["a"] = 1
    assert dict(ordered) == {"a": 1} and as_mapping(ordered) == {"a": 1} and as_mapping(src) == src
    assert dict({"a": 1}) == {"a": 1} and dict[str, int](src) == src
    assert count_objects(dict(src)) == 2
    empty: dict[str, int] = dict({})
    empty["z"] = 1
    assert empty == {"z": 1}
    h = Holder(src)
    h.entries["c"] = 3
    assert len(h.entries) == 3 and len(src) == 2
    spread = {**src}
    spread["n"] = 0
    assert len(spread) == 3 and len(src) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dict_from_items, test_dict_from_items.__name__)
    registry.add_test_method(test_dict_from_pairs_list, test_dict_from_pairs_list.__name__)
    registry.add_test_method(test_dict_from_mapping, test_dict_from_mapping.__name__)
