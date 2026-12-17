# natpy-test: kind=case expect=run
# summary: set.pop() and dict.popitem() in a loop are linear in the container size; the default backend's hash table
#   rescanned every emptied bucket from the front on each call (100 000 elements took minutes)
# exercises: 02-runtime-library/collections.md
from __future__ import annotations
from test_registry import ITestRegistry


def test_set_pop_drains_every_element_once() -> None:
    n = 100000
    s = {i for i in range(n)}
    total = 0
    count = 0
    while len(s) > 0:
        total += s.pop()
        count += 1
    assert count == n
    assert total == n * (n - 1) // 2


def test_dict_popitem_drains_every_item_once() -> None:
    n = 100000
    d = {i: i * 2 for i in range(n)}
    keys = 0
    values = 0
    while len(d) > 0:
        k, v = d.popitem()
        assert v == k * 2
        keys += k
        values += v
    assert keys == n * (n - 1) // 2
    assert values == 2 * keys


def test_refill_after_partial_drain() -> None:
    s = {i for i in range(1000)}
    seen = {-1}
    seen.clear()
    for _ in range(700):
        x = s.pop()
        assert x not in s
        seen.add(x)
    for i in range(1000, 1200):
        s.add(i)
    assert len(s) == 500
    rest = 0
    while len(s) > 0:
        x = s.pop()
        assert x not in seen
        rest += 1
    assert rest == 500
    d = {"a": 1, "b": 2}
    d.popitem()
    d["c"] = 3
    d.popitem()
    d.popitem()
    assert len(d) == 0
    d["z"] = 26
    assert d.popitem() == ("z", 26)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_set_pop_drains_every_element_once, test_set_pop_drains_every_element_once.__name__)
    registry.add_test_method(test_dict_popitem_drains_every_item_once, test_dict_popitem_drains_every_item_once.__name__)
    registry.add_test_method(test_refill_after_partial_drain, test_refill_after_partial_drain.__name__)
