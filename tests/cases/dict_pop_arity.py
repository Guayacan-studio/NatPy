# natpy-test: kind=case expect=run
# summary: `pop(key)` raises KeyError on a missing key while `pop(key, default)` returns the default,
#   for dict, OrderedDict and a nullable value type -- the call's own arity picks the behavior.
# exercises: docs/04-compiler-internals/known-gaps.md (dict.pop), docs/02-runtime-library/collections.md

from __future__ import annotations

from collections import OrderedDict

from test_registry import ITestRegistry


def test_dict_pop_present_and_missing() -> None:
    d: dict[str, int] = {"a": 1, "b": 2}
    assert d.pop("a") == 1
    assert len(d) == 1
    raised = False
    try:
        d.pop("zz")
    except KeyError:
        raised = True

    assert raised
    assert len(d) == 1


def test_dict_pop_with_default_never_raises() -> None:
    d: dict[str, int] = {"b": 2}
    assert d.pop("zz", 7) == 7
    assert d.pop("b", 7) == 2
    assert d.pop("b", None) is None
    assert len(d) == 0


def test_ordered_dict_pop() -> None:
    od: OrderedDict[str, int] = OrderedDict()
    od["x"] = 5
    assert od.pop("x") == 5
    assert len(od) == 0
    raised = False
    try:
        od.pop("x")
    except KeyError:
        raised = True

    assert raised
    assert od.pop("x", 9) == 9


def test_nullable_value_present_none_is_not_missing() -> None:
    n: dict[str, int | None] = {"k": None}
    assert n.pop("k") is None
    assert len(n) == 0
    raised = False
    try:
        n.pop("k")
    except KeyError:
        raised = True

    assert raised


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dict_pop_present_and_missing, test_dict_pop_present_and_missing.__name__)
    registry.add_test_method(
        test_dict_pop_with_default_never_raises, test_dict_pop_with_default_never_raises.__name__
    )
    registry.add_test_method(test_ordered_dict_pop, test_ordered_dict_pop.__name__)
    registry.add_test_method(
        test_nullable_value_present_none_is_not_missing, test_nullable_value_present_none_is_not_missing.__name__
    )
