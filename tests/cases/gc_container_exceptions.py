# natpy-test: kind=case expect=run
# summary: an exception from a key's `__hash__`/`__eq__` inside a dict/set/list operation propagates catchably and
#   leaves the container unchanged on both backends, and dict/set call `__hash__` once per operation on the argument
#   key, never again on a stored key when the table grows
# exercises: known-gaps.md §7, collections.md §6-7, third_party/sgcl/SPEC.md §3.6 §5.3

from __future__ import annotations
from dataclasses import dataclass
from test_registry import ITestRegistry
from natpy import __emit_cpp__


_hash_calls: list[int] = [0]
_eq_calls: list[int] = [0]


class Key:
    value: int
    bad_hash: bool
    bad_eq: bool

    def __init__(self, value: int, bad_hash: bool = False, bad_eq: bool = False) -> None:
        self.value = value
        self.bad_hash = bad_hash
        self.bad_eq = bad_eq

    def __hash__(self) -> int:
        _hash_calls[0] += 1
        if self.bad_hash:
            raise ValueError("bad hash")
        return self.value % 7

    def __eq__(self, other: object) -> bool:
        _eq_calls[0] += 1
        if isinstance(other, Key):
            if self.bad_eq or other.bad_eq:
                raise RuntimeError("bad eq")
            return self.value == other.value
        return False


def _exact_hash_counts() -> bool:
    # CPython and SGCL call __hash__ once per operation; under --no-gc std::unordered_map's count is the C++ library's.
    exact: bool = True
    __emit_cpp__("#if defined(NATPY_RT_NO_GC)\n    exact = false;\n#endif")
    return exact


def _check_hash_calls(expected: int) -> None:
    if _exact_hash_counts():
        assert _hash_calls[0] == expected
    else:
        assert _hash_calls[0] >= expected


@dataclass
class Point:
    x: int


def test_dict_hash_raises_and_dict_is_unchanged() -> None:
    d: dict[Key, int] = {}
    for i in range(20):
        d[Key(i)] = i
    caught = False
    try:
        d[Key(99, bad_hash=True)] = 99
    except ValueError:
        caught = True
    assert caught
    assert len(d) == 20
    for i in range(20):
        assert d[Key(i)] == i
    caught = False
    try:
        print(Key(5, bad_hash=True) in d)
    except ValueError:
        caught = True
    assert caught


def test_dict_eq_raises_on_lookup() -> None:
    d: dict[Key, int] = {Key(1): 1, Key(2): 2}
    caught = False
    try:
        print(d[Key(1, bad_eq=True)])
    except RuntimeError:
        caught = True
    assert caught
    assert len(d) == 2
    assert d[Key(2)] == 2


def test_set_hash_raises_and_set_is_unchanged() -> None:
    s: set[Key] = set()
    for i in range(10):
        s.add(Key(i))
    caught = False
    try:
        s.add(Key(3, bad_hash=True))
    except ValueError:
        caught = True
    assert caught
    assert len(s) == 10
    assert Key(3) in s
    caught = False
    try:
        s.discard(Key(4, bad_eq=True))
    except RuntimeError:
        caught = True
    assert caught
    assert len(s) == 10


def test_unhashable_dataclass_key() -> None:
    d: dict[Point, int] = {}
    caught = False
    try:
        d[Point(1)] = 1
    except TypeError:
        caught = True
    assert caught
    assert len(d) == 0
    s: set[Point] = set()
    caught = False
    try:
        s.add(Point(2))
    except TypeError:
        caught = True
    assert caught
    assert len(s) == 0


def test_list_eq_raises() -> None:
    items: list[Key] = [Key(1), Key(2), Key(3)]
    caught = False
    try:
        print(items.index(Key(2, bad_eq=True)))
    except RuntimeError:
        caught = True
    assert caught
    assert len(items) == 3


def test_hash_called_once_per_operation() -> None:
    d: dict[Key, int] = {}
    keys: list[Key] = [Key(i) for i in range(200)]
    _hash_calls[0] = 0
    for k in keys:
        d[k] = k.value
    _check_hash_calls(200)
    _hash_calls[0] = 0
    total = 0
    for k in keys:
        total += d[k]
    _check_hash_calls(200)
    assert total == 199 * 200 // 2
    s: set[Key] = set()
    _hash_calls[0] = 0
    for k in keys:
        s.add(k)
    _check_hash_calls(200)
    assert len(s) == 200


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dict_hash_raises_and_dict_is_unchanged, test_dict_hash_raises_and_dict_is_unchanged.__name__)
    registry.add_test_method(test_dict_eq_raises_on_lookup, test_dict_eq_raises_on_lookup.__name__)
    registry.add_test_method(test_set_hash_raises_and_set_is_unchanged, test_set_hash_raises_and_set_is_unchanged.__name__)
    registry.add_test_method(test_unhashable_dataclass_key, test_unhashable_dataclass_key.__name__)
    registry.add_test_method(test_list_eq_raises, test_list_eq_raises.__name__)
    registry.add_test_method(test_hash_called_once_per_operation, test_hash_called_once_per_operation.__name__)
