# natpy-test: kind=case expect=run
# summary: json.dumps of containers of any element type, held in an object or not: typed lists, dicts, tuples,
#   OrderedDict, non-str keys, hooks, indent, separators and sort_keys
# exercises: 05-stdlib/scope-triage.md

from __future__ import annotations

import json
from collections import OrderedDict
from dataclasses import dataclass

from test_registry import ITestRegistry


@dataclass
class P:
    x: int


def conv(o: object) -> object:
    if isinstance(o, P):
        return {"x": o.x}
    raise TypeError("no")


def test_json_typed_containers() -> None:
    counts: dict[str, int] = {"b": 1, "a": 2}
    print(json.dumps(counts, sort_keys=True), json.dumps([1, 2]), json.dumps(["n", "é"], ensure_ascii=False))
    print(json.dumps((1, "a")), json.dumps([(1, 2), (3, 4)]), json.dumps([[1.5], []]), json.dumps([True, False]))
    print(json.dumps({"k": [1, None]}), json.dumps({"k": {"z": [1, 2]}}, indent="  "))
    print(json.dumps([[1, 2], [3]], indent="\t"), json.dumps(counts, sort_keys=True, separators=(",", ":")))
    nums: dict[int, str] = {10: "a", 9: "b"}
    print(json.dumps(nums, sort_keys=True), json.dumps({1.5: 1}), json.dumps({True: 1}))
    od: OrderedDict[str, list[int]] = OrderedDict()
    od["z"] = [1]
    od["a"] = [2, 3]
    print(json.dumps(od), json.dumps(od, sort_keys=True, indent=" "))
    print(json.dumps([P(1), P(2)], default=conv), json.dumps({"p": P(3)}, default=conv))
    try:
        print(json.dumps({(1, 2): 3}))
    except TypeError as e:
        print(e)
    print(json.dumps({(1, 2): 3}, skipkeys=True))
    try:
        print(json.dumps([{1}]))
    except TypeError as e:
        print(e)
    cyc: list[object] = []
    cyc.append(cyc)
    try:
        print(json.dumps(cyc))
    except ValueError as e:
        print(e)
    e1: list[int] = []
    e2: dict[str, int] = {}
    print(json.dumps(e1, indent=" "), json.dumps(e2, indent=" "), json.dumps([float("inf")]))
    vt: tuple[int, ...] = (1, 2)
    print(json.dumps(vt), json.dumps({"a": vt}), json.dumps([None, "x"]))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_json_typed_containers, test_json_typed_containers.__name__)
