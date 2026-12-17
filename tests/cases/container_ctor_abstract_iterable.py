# natpy-test: kind=case expect=run
# summary: set()/frozenset()/list()/bytes()/bytearray() construction from an abstract Sequence[T]/Iterable[T]/Iterator[T] (or dict/str) argument lowers through the iterator protocol, not a raw range-for
# exercises: 03-semantics/control-flow.md, 04-compiler-internals/cpp-glue.md, 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Sequence, Iterable, Iterator


def set_from_seq(items: Sequence[int]) -> set[int]:
    return set(items)


def frozenset_from_iterable(items: Iterable[int]) -> frozenset[int]:
    return frozenset(items)


def list_from_seq(items: Sequence[int]) -> list[int]:
    return list(items)


def bytes_from_seq(items: Sequence[int]) -> bytes:
    return bytes(items)


def bytearray_from_iterable(items: Iterable[int]) -> bytearray:
    return bytearray(items)


def set_from_iter(it: Iterator[int]) -> set[int]:
    return set(it)


class Bag(Iterable[int]):
    _items: list[int]

    def __init__(self, items: list[int]) -> None:
        self._items = items

    def __iter__(self) -> Iterator[int]:
        return self._items.__iter__()


def set_from_bag(b: Bag) -> set[int]:
    return set(b)


def test_set_from_abstract_sequence() -> None:
    s: set[int] = set_from_seq([1, 2, 2, 3])
    assert len(s) == 3
    assert 1 in s
    assert 2 in s
    assert 3 in s
    total: int = 0
    for v in s:
        total = total + v
    assert total == 6


def test_frozenset_from_abstract_iterable() -> None:
    fs: frozenset[int] = frozenset_from_iterable([5, 5, 6])
    assert len(fs) == 2
    assert 5 in fs
    assert 6 in fs


def test_list_from_abstract_sequence() -> None:
    l: list[int] = list_from_seq([4, 5, 6])
    assert len(l) == 3
    assert l[0] == 4
    assert l[1] == 5
    assert l[2] == 6


def test_bytes_from_abstract_sequence() -> None:
    b: bytes = bytes_from_seq([65, 66, 67])
    assert len(b) == 3
    assert b[0] == 65
    assert b[1] == 66
    assert b[2] == 67


def test_bytearray_from_abstract_iterable() -> None:
    ba: bytearray = bytearray_from_iterable([68, 69])
    assert len(ba) == 2
    assert ba[0] == 68
    assert ba[1] == 69


def test_set_from_iterator() -> None:
    s: set[int] = set_from_iter(iter([1, 2, 2, 3]))
    assert len(s) == 3
    assert 1 in s
    assert 3 in s


def test_set_from_user_defined_iterable() -> None:
    s: set[int] = set_from_bag(Bag([7, 8, 7]))
    assert len(s) == 2
    assert 7 in s
    assert 8 in s


def test_set_from_str_and_dict() -> None:
    chars: set[str] = set('abab')
    assert len(chars) == 2
    assert 'a' in chars
    assert 'b' in chars
    d: dict[int, str] = dict()
    d[10] = 'x'
    d[20] = 'y'
    keys: set[int] = set(d)
    assert len(keys) == 2
    assert 10 in keys
    assert 20 in keys


def test_concrete_container_args_unchanged() -> None:
    s: set[int] = set([1, 2, 3])
    assert len(s) == 3
    fs: frozenset[int] = frozenset([1, 2, 3])
    assert len(fs) == 3
    b: bytes = bytes([65, 66])
    assert len(b) == 2
    l: list[int] = list([7, 8])
    assert len(l) == 2
    assert l[0] == 7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_set_from_abstract_sequence, test_set_from_abstract_sequence.__name__)
    registry.add_test_method(test_frozenset_from_abstract_iterable, test_frozenset_from_abstract_iterable.__name__)
    registry.add_test_method(test_list_from_abstract_sequence, test_list_from_abstract_sequence.__name__)
    registry.add_test_method(test_bytes_from_abstract_sequence, test_bytes_from_abstract_sequence.__name__)
    registry.add_test_method(test_bytearray_from_abstract_iterable, test_bytearray_from_abstract_iterable.__name__)
    registry.add_test_method(test_set_from_iterator, test_set_from_iterator.__name__)
    registry.add_test_method(test_set_from_user_defined_iterable, test_set_from_user_defined_iterable.__name__)
    registry.add_test_method(test_set_from_str_and_dict, test_set_from_str_and_dict.__name__)
    registry.add_test_method(test_concrete_container_args_unchanged, test_concrete_container_args_unchanged.__name__)
