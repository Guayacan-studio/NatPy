# natpy-test: kind=case expect=run
# summary: probe for dict[K, V](iterable_of_pairs) construction -- confirms dict.__init__'s new
#   optional-iterable parameter (mirroring list[T]/set[T].__init__) works end to end.
from __future__ import annotations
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


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dict_from_items, test_dict_from_items.__name__)
    registry.add_test_method(test_dict_from_pairs_list, test_dict_from_pairs_list.__name__)
