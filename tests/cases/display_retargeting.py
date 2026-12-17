# natpy-test: kind=case expect=run
# summary: one container-display retargeting rule shared by assignment, call arguments, return
#   statements and overload selection -- a `[...]`/`{...}`/`{k: v}` display is built directly at the
#   slot's element type(s), so `[1, 2]` fills `list[float]`, `{"a": 1}` fills `dict[str, float]`,
#   `{1: "x"}` fills `dict[float, str]`, nested displays recurse, empty displays take the slot's type,
#   and a non-display `list[int]` value stays invariant.
# exercises: 02-runtime-library/collections.md §10, 03-semantics/functions-and-calls.md §11
from __future__ import annotations

from typing import Iterable, overload

from test_registry import ITestRegistry


def total(xs: list[float]) -> float:
    s = 0.0
    for x in xs:
        s += x
    return s


def weigh(d: dict[str, float]) -> float:
    s = 0.0
    for k in d:
        s += d[k]
    return s


def label(d: dict[float, str]) -> float:
    s = 0.0
    for k in d:
        s += k * len(d[k])
    return s


def count_set(s: set[float]) -> int:
    return len(s)


def nested_total(rows: list[list[float]]) -> float:
    s = 0.0
    for r in rows:
        s += total(r)
    return s


def table_total(t: dict[str, list[float]]) -> float:
    s = 0.0
    for k in t:
        s += total(t[k])
    return s


def list_of_dicts(ds: list[dict[str, float]]) -> float:
    s = 0.0
    for d in ds:
        s += weigh(d)
    return s


def ret_list() -> list[float]:
    return [1, 2, 3]


def ret_dict() -> dict[str, float]:
    return {"a": 1, "b": 2}


def ret_keys() -> dict[float, str]:
    return {1: "x", 2: "y"}


def ret_set() -> set[float]:
    return {1, 2}


def ret_nested() -> list[dict[str, float]]:
    return [{"a": 1}, {}]


# Each overload's own body is checked against its parameter type, so a wrong selection is a type error.
@overload
def pick(x: str) -> str: ...
@overload
def pick(x: list[float]) -> str: ...
@overload
def pick(x: dict[str, float]) -> str: ...
@overload
def pick(x: dict[float, str]) -> str: ...
def pick(x: str | list[float] | dict[str, float] | dict[float, str]) -> str:
    return "n=" + str(len(x))


@overload
def shape(x: list[list[float]]) -> str: ...
@overload
def shape(x: dict[str, list[float]]) -> str: ...
def shape(x: list[list[float]] | dict[str, list[float]]) -> str:
    return "n=" + str(len(x))


def test_assignment() -> None:
    a: list[float] = [1, 2]
    assert a[0] == 1.0 and len(a) == 2
    a.append(2.5)
    assert total(a) == 5.5
    d: dict[str, float] = {"a": 1, "b": 2.5}
    assert d["a"] == 1.0 and d["b"] == 2.5
    k: dict[float, str] = {1: "x", 2.5: "y"}
    assert k[1.0] == "x" and k[2.5] == "y"
    both: dict[float, float] = {1: 2, 3: 4}
    assert both[1.0] == 2.0
    s: set[float] = {1, 2, 2}
    assert len(s) == 2
    flags: list[int] = [True, False]
    assert flags[0] == 1 and flags[1] == 0


def test_call_args() -> None:
    assert total([1, 2, 3]) == 6.0
    assert weigh({"a": 1, "b": 2}) == 3.0
    assert label({1: "x", 2: "yy"}) == 5.0
    assert count_set({1, 2, 2}) == 2
    assert nested_total([[1, 2], [3], []]) == 6.0
    assert table_total({"a": [1, 2], "b": []}) == 3.0
    assert list_of_dicts([{"a": 1}, {"b": 2}, {}]) == 3.0


def test_returns() -> None:
    assert total(ret_list()) == 6.0
    assert weigh(ret_dict()) == 3.0
    assert label(ret_keys()) == 3.0
    assert count_set(ret_set()) == 2
    assert len(ret_nested()) == 2 and weigh(ret_nested()[0]) == 1.0


def test_overloads() -> None:
    assert pick("abc") == "n=3"
    assert pick([1, 2]) == "n=2"
    assert pick([]) == "n=0"
    assert pick({"a": 1}) == "n=1"
    assert pick({1: "x", 2: "y"}) == "n=2"
    assert pick({"a": 1, "b": 2.5, "c": 3}) == "n=3"
    assert shape([[1, 2], []]) == "n=2"
    assert shape({"a": [1]}) == "n=1"


def test_nested_and_empty() -> None:
    n: list[dict[str, float]] = [{"a": 1}, {}]
    assert len(n) == 2 and n[0]["a"] == 1.0 and len(n[1]) == 0
    m: dict[str, list[float]] = {"a": [1, 2], "b": []}
    assert total(m["a"]) == 3.0 and len(m["b"]) == 0
    deep: dict[str, dict[float, list[float]]] = {"x": {1: [1, 2]}}
    assert total(deep["x"][1.0]) == 3.0
    e: list[float] = []
    e.append(1)
    ed: dict[str, float] = {}
    ed["a"] = 2
    assert total(e) == 1.0 and weigh(ed) == 2.0


def test_invariance_positive() -> None:
    xs = [1.0, 2.0]
    assert total(xs) == 3.0
    ds = {"a": 1.5}
    assert weigh(ds) == 1.5
    ints = [1, 2]
    copy: list[float] = [float(i) for i in ints]
    assert total(copy) == 3.0
    mixed: list[float] = [1, 2.5]
    assert total(mixed) == 3.5


def sum_iter(xs: Iterable[float]) -> float:
    s = 0.0
    for x in xs:
        s += x
    return s


def test_variables_and_unpacking() -> None:
    n = len("ab")
    a: list[float] = [n, 2]
    assert total(a) == 4.0
    s: set[float] = {n, 3}
    assert count_set(s) == 2
    d: dict[str, float] = {"a": n}
    k: dict[float, str] = {n: "x"}
    assert d["a"] == 2.0 and k[2.0] == "x"
    ints = [1, 2]
    assert total([*ints, 3]) == 6.0
    m = {"a": 1}
    merged: dict[str, float] = {**m, "b": 2}
    assert weigh(merged) == 3.0
    assert sum_iter([1, 2]) == 3.0
    assert sum_iter({1, 2}) == 3.0
    assert pick([*ints]) == "n=2"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_assignment, test_assignment.__name__)
    registry.add_test_method(test_call_args, test_call_args.__name__)
    registry.add_test_method(test_returns, test_returns.__name__)
    registry.add_test_method(test_overloads, test_overloads.__name__)
    registry.add_test_method(test_nested_and_empty, test_nested_and_empty.__name__)
    registry.add_test_method(test_invariance_positive, test_invariance_positive.__name__)
    registry.add_test_method(test_variables_and_unpacking, test_variables_and_unpacking.__name__)
