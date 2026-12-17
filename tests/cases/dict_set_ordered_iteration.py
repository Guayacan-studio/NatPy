# natpy-test: kind=case expect=run
# summary: where the order of a dict or set reaches the result, the documented substitutes are deterministic -- sorted(d), sorted(d.items()), sorted(s), a list kept in append order, and OrderedDict's insertion order
# exercises: 02-runtime-library/collections.md, 03-semantics/control-flow.md §1c

from __future__ import annotations
from collections import OrderedDict
from test_registry import ITestRegistry

NAMES: list[str] = ["zeta", "alpha", "mid", "beta", "omega", "one", "kappa", "delta"]


def test_sorted_keys_and_items() -> None:
    d: dict[str, int] = {}
    for n in NAMES:
        d[n] = len(n)
    keys = [k for k in sorted(d)]
    assert keys == ["alpha", "beta", "delta", "kappa", "mid", "omega", "one", "zeta"]
    lines = ""
    for k, v in sorted(d.items()):
        lines += k + "=" + str(v) + ";"
    assert lines == "alpha=5;beta=4;delta=5;kappa=5;mid=3;omega=5;one=3;zeta=4;"
    assert len(d) == 8 and d["mid"] == 3


def test_sorted_set() -> None:
    s: set[int] = {30, 5, 17, 2, 99, 1, 64}
    assert sorted(s) == [1, 2, 5, 17, 30, 64, 99]
    total = 0
    for x in sorted(s):
        total = total * 3 + x
    assert total == ((((((1 * 3 + 2) * 3 + 5) * 3 + 17) * 3 + 30) * 3 + 64) * 3 + 99)


def test_list_keeps_insertion_order() -> None:
    order: list[str] = []
    seen: set[str] = set()
    for _round in range(2):
        for n in NAMES:
            if n not in seen:
                seen.add(n)
                order.append(n)
    assert order == NAMES


def test_ordered_dict_keeps_insertion_order() -> None:
    od: OrderedDict[str, int] = OrderedDict()
    for n in NAMES:
        od[n] = len(n)
    assert [k for k in od] == NAMES
    first = ""
    for k in od:
        first = k
        break
    assert first == "zeta"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_sorted_keys_and_items, test_sorted_keys_and_items.__name__)
    registry.add_test_method(test_sorted_set, test_sorted_set.__name__)
    registry.add_test_method(test_list_keeps_insertion_order, test_list_keeps_insertion_order.__name__)
    registry.add_test_method(test_ordered_dict_keeps_insertion_order, test_ordered_dict_keeps_insertion_order.__name__)
