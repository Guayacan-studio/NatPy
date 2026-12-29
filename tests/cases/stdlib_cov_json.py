# natpy-test: kind=case expect=run
# summary: json -- constants that are not finite, words cut short, keys of every type sorted and skipped, hooks on empty
#   objects, and containers written with a default hook, without the circular check and nested past any limit
# exercises: runtime/python/natpy_stdlib/json.py

from __future__ import annotations
import json
import math
from collections import OrderedDict
from typing import Callable, cast
from test_registry import ITestRegistry


class _Point:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


def _error(run: Callable[[], object | None]) -> str:
    try:
        run()
    except json.JSONDecodeError as e:
        return "JSONDecodeError: " + str(e)
    except ValueError as e:
        return "ValueError: " + str(e)
    except TypeError as e:
        return "TypeError: " + str(e)[:40]
    return "nothing"


def test_constants_and_words() -> None:
    assert json.dumps([math.nan, math.inf, -math.inf]) == "[NaN, Infinity, -Infinity]"
    assert math.isnan(cast(float, json.loads("NaN")))
    assert cast(float, json.loads(" Infinity\t")) == math.inf and cast(float, json.loads("\t-Infinity\r\n")) == -math.inf
    for text in ("tru", "fals", "nul", "Na", "Infinit", "-Infinit", "x", "", "[1,\t2", "+1", "-"):
        print(repr(text), _load_error(text))


def _load_error(text: str) -> str:
    return _error(lambda: json.loads(text))


def test_many_keys() -> None:
    names: list[str] = ["key" + str(i) for i in range(300)] + ["k" * 80]
    text: str = "[" + ",".join(['{"' + n + '": "' + n + '"}' for n in names + names]) + "]"
    assert repr(json.loads(text)) == "[" + ", ".join(["{'" + n + "': '" + n + "'}" for n in names + names]) + "]"


def test_keys_of_other_types() -> None:
    assert json.dumps({True: 1}) == '{"true": 1}' and json.dumps({False: 1}, sort_keys=True) == '{"false": 1}'
    assert json.dumps({2: "b", 10: "c", 1: "a"}, sort_keys=True) == '{"1": "a", "2": "b", "10": "c"}'
    assert json.dumps({2.5: 1, 0.5: 2, math.inf: 3}, sort_keys=True) == '{"0.5": 2, "2.5": 1, "Infinity": 3}'
    empty: str | None = None
    assert json.dumps({empty: 1}) == '{"null": 1}' and json.dumps({empty: 1}, sort_keys=True) == '{"null": 1}'
    mixed: dict[object, int] = {True: 1, 0: 2, 2.5: 3}
    assert json.dumps(mixed, sort_keys=True) == '{"0": 2, "true": 1, "2.5": 3}'
    texts: dict[object, int] = {"b": 1, "a": 2}
    assert json.dumps(texts, sort_keys=True) == '{"a": 2, "b": 1}'
    unordered: dict[object, int] = {"a": 1, 2: 2}
    refused: str = _error(lambda: json.dumps(unordered, sort_keys=True))
    assert refused.startswith("TypeError: '<' not supported")
    nones: dict[object | None, int] = {None: 1, 2: 2}
    assert _error(lambda: json.dumps(nones, sort_keys=True)).startswith("TypeError: '<' not supported")
    for odd in (cast(object, 2), None):
        after: OrderedDict[object | None, int] = OrderedDict()
        after["a"] = 1
        after[odd] = 2
        assert _error(_sorted(after)).startswith("TypeError: '<' not supported")
    pairs: dict[tuple[int, int], int] = {(1, 2): 3}
    assert _error(lambda: json.dumps(pairs)).startswith("TypeError: keys must be str, int, float, bool")
    assert json.dumps(pairs, skipkeys=True) == "{}"


def _sorted(keys: OrderedDict[object | None, int]) -> Callable[[], object | None]:
    return lambda: json.dumps(keys, sort_keys=True)


def _plain(o: object) -> object:
    if isinstance(o, _Point):
        return {"x": o.x}
    raise TypeError("no")


def test_default_hook() -> None:
    d: dict[str, object | None] = {"b": _Point(1), "a": [_Point(2)]}
    assert json.dumps(d, default=_plain, sort_keys=True) == '{"a": [{"x": 2}], "b": {"x": 1}}'
    one: dict[str, object | None] = {"p": _Point(3)}
    assert json.dumps(one, default=_plain) == '{"p": {"x": 3}}'
    assert _error(lambda: json.dumps(one, default=lambda o: o)) == "ValueError: Circular reference detected"


def test_circular() -> None:
    ring: list[object | None] = []
    ring.append(ring)
    assert _error(lambda: json.dumps(ring)) == "ValueError: Circular reference detected"
    outer: list[object | None] = ring
    for _ in range(40):
        outer = [outer]
    assert _error(lambda: json.dumps(outer)) == "ValueError: Circular reference detected"
    # The ring closes past the depth where containers are compared one by one.
    bottom: list[object | None] = []
    deep: list[object | None] = bottom
    for _ in range(50):
        deep = [deep]
    bottom.append([bottom])
    assert _error(lambda: json.dumps(deep)) == "ValueError: Circular reference detected"
    flat: list[object | None] = [1]
    for _ in range(50):
        flat = [flat, 2]
    assert json.dumps(flat, check_circular=False) == json.dumps(flat)


def test_hooks() -> None:
    def count(pairs: list[tuple[str, object | None]]) -> object | None:
        return len(pairs)

    assert cast(int, json.loads("{}", object_pairs_hook=count)) == 0
    assert cast(int, json.loads('{"a": 1, "a": 2}', object_pairs_hook=count)) == 2
    assert cast(int, json.loads("{}", object_hook=lambda d: len(d))) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_constants_and_words, test_constants_and_words.__name__)
    registry.add_test_method(test_many_keys, test_many_keys.__name__)
    registry.add_test_method(test_keys_of_other_types, test_keys_of_other_types.__name__)
    registry.add_test_method(test_default_hook, test_default_hook.__name__)
    registry.add_test_method(test_circular, test_circular.__name__)
    registry.add_test_method(test_hooks, test_hooks.__name__)
