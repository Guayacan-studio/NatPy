# natpy-test: kind=case expect=run
# summary: a container's constructor fills it however the class is named -- bare, with type arguments, through the
#   builtins module, through an import alias, in a generic function, from a spread and from a generator -- and so do the
#   functions the compiler knows by name
# exercises: 02-runtime-library/collections.md §7, §10

from __future__ import annotations
import builtins
import collections
import copy
import dataclasses
import typing
from builtins import bytearray as ByteArray
from builtins import dict as Dict
from builtins import frozenset as Frozen
from builtins import list as List
from builtins import set as Set
from copy import deepcopy as deep
from dataclasses import asdict as as_dict
from dataclasses import astuple as as_tuple
from dataclasses import is_dataclass as is_data
from dataclasses import replace as changed
from typing import Iterable, Iterator
from typing import cast as as_type
from test_registry import ITestRegistry


@dataclasses.dataclass
class _Point:
    x: int
    y: int


def _counted(seen: list[int], n: int) -> Iterator[int]:
    for i in range(n):
        seen.append(i)
        yield i


def _frozen_of[T](items: Iterable[T]) -> frozenset[T]:
    return frozenset[T](items)


def _set_of[T](items: Iterable[T]) -> set[T]:
    return set[T](items)


def _list_of[T](items: Iterable[T]) -> list[T]:
    return list[T](items)


def test_frozenset() -> None:
    xs: list[int] = [3, 1, 2, 3]
    want: list[int] = [1, 2, 3]
    assert sorted(frozenset(xs)) == want
    assert sorted(frozenset[int](xs)) == want
    assert sorted(builtins.frozenset(xs)) == want
    assert sorted(builtins.frozenset[int](xs)) == want
    assert sorted(Frozen(xs)) == want
    assert sorted(Frozen[int](xs)) == want
    assert sorted(_frozen_of(xs)) == want
    assert sorted(_frozen_of(["b", "a", "b"])) == ["a", "b"]
    spread: tuple[list[int]] = (xs,)
    assert sorted(frozenset[int](*spread)) == want
    assert sorted(frozenset[int](range(3))) == [0, 1, 2]
    assert sorted(frozenset[int]({5: "a", 4: "b"})) == [4, 5]
    assert len(frozenset[int]()) == 0 and len(Frozen[int]()) == 0 and len(builtins.frozenset[int]()) == 0
    assert frozenset[int](xs) == frozenset(want) and hash(frozenset[int](xs)) == hash(frozenset(want))


def test_set() -> None:
    xs: list[int] = [3, 1, 2, 3]
    want: list[int] = [1, 2, 3]
    assert sorted(set(xs)) == want
    assert sorted(set[int](xs)) == want
    assert sorted(builtins.set(xs)) == want
    assert sorted(builtins.set[int](xs)) == want
    assert sorted(Set(xs)) == want
    assert sorted(Set[int](xs)) == want
    assert sorted(_set_of(xs)) == want
    spread: tuple[list[int]] = (xs,)
    assert sorted(set[int](*spread)) == want
    assert sorted(set[int](range(3))) == [0, 1, 2]
    assert len(set[int]()) == 0 and len(Set[int]()) == 0 and len(builtins.set[int]()) == 0


def test_a_generator_runs_once() -> None:
    seen: list[int] = []
    assert sorted(frozenset[int](_counted(seen, 3))) == [0, 1, 2] and seen == [0, 1, 2]
    assert sorted(set[int](_counted(seen, 2))) == [0, 1] and seen == [0, 1, 2, 0, 1]
    seen.clear()
    assert sorted(builtins.frozenset(_counted(seen, 3))) == [0, 1, 2] and seen == [0, 1, 2]
    assert sorted(builtins.set(_counted(seen, 1))) == [0] and seen == [0, 1, 2, 0]
    seen.clear()
    assert sorted(Frozen(_counted(seen, 2))) == [0, 1] and sorted(Set(_counted(seen, 1))) == [0]
    assert sorted(_frozen_of(_counted(seen, 1))) == [0] and sorted(_set_of(_counted(seen, 1))) == [0]
    assert seen == [0, 1, 0, 0, 0]
    assert sorted(frozenset[int](i * i for i in range(3))) == [0, 1, 4]
    assert sorted(set[int](i * i for i in range(3))) == [0, 1, 4]


def test_the_other_containers() -> None:
    xs: list[int] = [3, 1, 2]
    spread: tuple[list[int]] = (xs,)
    assert list[int](xs) == xs and builtins.list(xs) == xs and List(xs) == xs and List[int](xs) == xs
    assert _list_of(xs) == xs and list[int](*spread) == xs and list[int](i for i in xs) == xs
    d: dict[int, str] = {1: "a", 2: "b"}
    pairs: list[tuple[int, str]] = [(1, "a"), (2, "b")]
    assert dict[int, str](d) == d and builtins.dict(d) == d and Dict(d) == d and Dict[int, str](d) == d
    assert dict[int, str](pairs) == d and builtins.dict(pairs) == d and Dict(pairs) == d
    assert list(collections.OrderedDict[int, str](pairs).items()) == pairs
    assert builtins.bytes([65, 66]) == b"AB" and builtins.bytearray([65, 66]) == b"AB" and ByteArray([65]) == b"A"


def test_functions_through_the_module() -> None:
    xs: list[int] = [3, 1, 2]
    assert builtins.list(builtins.zip(xs, "abc")) == [(3, "a"), (1, "b"), (2, "c")]
    assert builtins.sorted(xs) == [1, 2, 3] and builtins.sum(xs) == 6
    assert builtins.max(xs) == 3 and builtins.min(xs) == 1
    assert builtins.ascii("\u00e9") == "'\\xe9'"


def test_functions_the_compiler_knows() -> None:
    nested: list[list[int]] = [[1], [2]]
    first = copy.deepcopy(nested)
    second = deep(nested)
    nested[0].append(3)
    assert first == [[1], [2]] and second == [[1], [2]]
    p = _Point(1, 2)
    assert dataclasses.astuple(p) == (1, 2) and as_tuple(p) == (1, 2)
    assert dataclasses.asdict(p) == {"x": 1, "y": 2} and as_dict(p) == {"x": 1, "y": 2}
    assert dataclasses.replace(p, x=5) == _Point(5, 2) and changed(p, y=5) == _Point(1, 5)
    assert dataclasses.is_dataclass(p) and is_data(p) and not is_data(3)
    text: object = "abc"
    assert as_type(str, text).upper() == "ABC" and typing.cast(str, text) is text


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_frozenset, test_frozenset.__name__)
    registry.add_test_method(test_set, test_set.__name__)
    registry.add_test_method(test_a_generator_runs_once, test_a_generator_runs_once.__name__)
    registry.add_test_method(test_the_other_containers, test_the_other_containers.__name__)
    registry.add_test_method(test_functions_through_the_module, test_functions_through_the_module.__name__)
    registry.add_test_method(test_functions_the_compiler_knows, test_functions_the_compiler_knows.__name__)
