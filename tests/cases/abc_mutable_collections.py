# natpy-test: kind=case expect=run
# summary: the mutable collection ABCs are real classes the builtin containers implement -- `MutableMapping`
#   (dict, OrderedDict, a user subclass using the mixins; `in`, `len`, `[]`, `[]=`, `del`, `get`, `pop`,
#   `setdefault`, `update`, `clear`, iteration), `MutableSequence` (list), `AbstractSet`/`Set` (set and
#   frozenset) and `MutableSet` (set), each through a parameter or return typed as the ABC
# exercises: 02-runtime-library/collections.md, 05-stdlib/scope-triage.md
from __future__ import annotations

from collections import OrderedDict
from collections.abc import MutableSequence, MutableSet, Set
from typing import AbstractSet, Iterator, Mapping, MutableMapping

from test_registry import ITestRegistry


class Box:
    d: dict[int, str]

    def __init__(self) -> None:
        self.d = {1: "a"}

    def props(self) -> MutableMapping[int, str]:
        return self.d


class Store(MutableMapping[str, int]):
    _data: dict[str, int]

    def __init__(self) -> None:
        self._data = {}

    def __getitem__(self, key: str) -> int:
        return self._data[key]

    def __setitem__(self, key: str, value: int) -> None:
        self._data[key] = value * 10

    def __delitem__(self, key: str) -> None:
        del self._data[key]

    def __contains__(self, key: object) -> bool:
        return key in self._data

    def __len__(self) -> int:
        return len(self._data)

    def __iter__(self) -> Iterator[str]:
        for k in self._data:
            yield k

    def keys(self) -> Iterator[str]:
        return iter(self._data.keys())

    def items(self) -> Iterator[tuple[str, int]]:
        return iter(self._data.items())

    def values(self) -> Iterator[int]:
        return iter(self._data.values())


def fill(m: MutableMapping[str, int]) -> int:
    m["a"] = 1
    m.setdefault("b", 2)
    m.update({"c": 3})
    total = 0
    for k in m:
        total += m[k]
    return total


def total_len(m: Mapping[str, int]) -> int:
    return len(m)


def push(xs: MutableSequence[int], x: int) -> int:
    xs.append(x)
    xs.insert(0, x)
    xs[1] = 7
    del xs[len(xs) - 1]
    return len(xs)


def members(s: AbstractSet[int]) -> int:
    n = 0
    for x in s:
        if x in s:
            n += 1
    return n


def grow(s: MutableSet[int]) -> int:
    s.add(4)
    s.discard(1)
    return len(s)


def test_mutable_mapping_of_dict() -> None:
    b = Box()
    assert 1 in b.props()
    assert 2 not in b.props()
    assert b.props().get(1) == "a"
    b.props()[2] = "b"
    assert len(b.props()) == 2
    del b.props()[1]
    assert b.props().pop(2, "z") == "b"
    assert len(b.d) == 0


def test_mutable_mapping_implementations() -> None:
    assert fill({}) == 6
    od: OrderedDict[str, int] = OrderedDict()
    assert fill(od) == 6
    s = Store()
    assert fill(s) == 60
    assert total_len(s) == 3
    assert s.pop("a", 0) == 10
    assert s.pop("zz", -1) == -1
    s.clear()
    assert len(s) == 0


def test_mutable_sequence_and_sets() -> None:
    xs = [1, 2]
    assert push(xs, 5) == 3
    assert xs == [5, 7, 2]
    assert members({1, 2, 3}) == 3
    assert members(frozenset([1])) == 1
    fs: Set[int] = frozenset([2, 3])
    assert 3 in fs
    st = {1, 2}
    assert grow(st) == 2
    assert st == {2, 4}


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_mutable_mapping_of_dict, test_mutable_mapping_of_dict.__name__)
    registry.add_test_method(test_mutable_mapping_implementations, test_mutable_mapping_implementations.__name__)
    registry.add_test_method(test_mutable_sequence_and_sets, test_mutable_sequence_and_sets.__name__)
