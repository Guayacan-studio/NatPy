# natpy-test: kind=case expect=run
# summary: list/dict/set/OrderedDict core operations: literals, aliasing (reference semantics), sorting, slicing, membership, and custom hash/eq; a mixed int/float display compared with a list[float] (element by element); a list of @value_type values with no __eq__ (stored and indexed; membership finds no distinct value)
# exercises: collections.md, control-flow.md, 02-runtime-library/collections.md, 05-stdlib/builtins.md, collections.md §7, operators-dunders.md §5b, 05-stdlib/scope-triage.md's OrderedDict row, collections.md §6

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable
from collections import OrderedDict
from natpy import value_type


# ---- list_basic ----

list_basic__items: list[int] = list()


def test_list_basic() -> None:
    list_basic__items.append(10)
    list_basic__items.append(20)
    list_basic__items.append(30)
    total: int = 0
    for item in list_basic__items:
        total = total + item
    assert total == 60
    assert len(list_basic__items) == 3


# ---- list_slicing ----

list_slicing__items: list[int] = list()


def test_list_slicing() -> None:
    list_slicing__items.append(1)
    list_slicing__items.append(2)
    list_slicing__items.append(3)
    list_slicing__items.append(4)
    list_slicing__items.append(5)
    middle: list[int] = list_slicing__items[1:3]
    assert len(middle) == 2
    assert middle[0] == 2
    assert middle[1] == 3
    reversed_items: list[int] = list_slicing__items[::-1]
    assert reversed_items[0] == 5
    assert reversed_items[4] == 1
    assert list_slicing__items[-1] == 5


# ---- list_sort ----

def negate(x: int) -> int:
    return -x


nums: list[int] = [3, 1, 4, 1, 5, 9, 2, 6]


a: list[int] = nums


def rank(w: str) -> int:
    if w == 'a':
        return 0
    if w == 'b':
        return 1
    return 2


def test_list_sort() -> None:
    a.sort()
    assert a[0] == 1
    assert a[3] == 3
    assert a[7] == 9
    neg_fn: Callable[[int], int] = negate
    key_opt: Callable[[int], int] | None = neg_fn
    b: list[int] = nums
    b.sort(key=key_opt)
    assert b[0] == 9
    assert b[7] == 1
    c: list[int] = nums
    c.sort(key=key_opt, reverse=True)
    assert c[0] == 1
    assert c[7] == 9
    d: list[int] = nums
    d.sort(reverse=True)
    assert d[0] == 9
    assert d[7] == 1
    letters: list[str] = ['b', 'a', 'b', 'a', 'c', 'b', 'a']
    rank_fn: Callable[[str], int] = rank
    rank_key: Callable[[str], int] | None = rank_fn
    letters.sort(key=rank_key)
    assert letters[0] == 'a'
    assert letters[1] == 'a'
    assert letters[2] == 'a'
    assert letters[3] == 'b'
    assert letters[4] == 'b'
    assert letters[5] == 'b'
    assert letters[6] == 'c'


# ---- dict_basic ----

scores: dict[str, int] = dict()


def test_dict_basic() -> None:
    scores['a'] = 1
    scores['b'] = 2
    assert scores['a'] == 1
    assert scores['b'] == 2


# ---- collection_literals ----

xs: list[int] = [1, 2, 3, 4, 5]


def sum_list(values: list[int]) -> int:
    total: int = 0
    for v in values:
        total += v
    return total


def test_collection_literals() -> None:
    assert len(xs) == 5
    assert xs[0] == 1
    assert xs[4] == 5
    empty_list: list[int] = []
    assert len(empty_list) == 0
    scores: dict[str, int] = {'alice': 90, 'bob': 85}
    assert len(scores) == 2
    assert scores['alice'] == 90
    assert scores['bob'] == 85
    empty_dict: dict[str, int] = {}
    assert len(empty_dict) == 0
    assert sum_list([10, 20, 30]) == 60


# ---- collections_aliasing ----

def append_via_alias(target: list[int]) -> None:
    target.append(99)


first: list[int] = list()


def test_collections_aliasing() -> None:
    first.append(1)
    first.append(2)
    second: list[int] = first
    second.append(3)
    assert len(first) == 3
    assert first[2] == 3
    append_via_alias(first)
    assert len(first) == 4
    assert first[3] == 99
    assert len(second) == 4


# ---- literal_sets ----

literal_sets__s: set[int] = {1, 2, 3, 2, 1}


def test_literal_sets() -> None:
    assert len(literal_sets__s) == 3
    assert 2 in literal_sets__s
    assert 9 not in literal_sets__s
    literal_sets__s.add(4)
    assert len(literal_sets__s) == 4
    assert 4 in literal_sets__s
    literal_sets__s.discard(100)
    assert len(literal_sets__s) == 4
    literal_sets__s.remove(4)
    assert len(literal_sets__s) == 3
    assert 4 not in literal_sets__s
    empty: set[int] = set()
    assert len(empty) == 0
    empty.add(7)
    assert 7 in empty
    names: set[str] = {'a', 'b', 'c'}
    assert len(names) == 3
    assert 'a' in names
    assert 'z' not in names
    fs: frozenset[int] = frozenset()
    assert len(fs) == 0


# ---- membership_testing ----

membership_testing__s: set[int] = {1, 2, 3}


def test_membership_testing() -> None:
    assert 2 in membership_testing__s
    assert 9 not in membership_testing__s
    d: dict[str, int] = {'a': 1, 'b': 2}
    assert 'a' in d
    assert 'z' not in d
    text: str = 'hello world'
    assert 'hello' in text
    assert 'world' in text
    assert 'xyz' not in text
    assert '' in text
    names: list[str] = ['a', 'b', 'c']
    assert 'b' in names
    assert 'z' not in names
    nums: list[int] = [10, 20, 30]
    assert 20 in nums
    assert 99 not in nums
    empty_list: list[int] = []
    assert 1 not in empty_list
    empty_dict: dict[str, int] = {}
    assert 'k' not in empty_dict


# ---- ordered_dict_basic ----

od: OrderedDict[str, int] = OrderedDict()


def test_ordered_dict_basic() -> None:
    od['banana'] = 2
    od['apple'] = 1
    od['cherry'] = 3
    assert len(od) == 3
    assert od['apple'] == 1
    assert od['banana'] == 2
    assert od['cherry'] == 3
    assert od.__contains__('apple')
    assert not od.__contains__('missing')
    insertion_order: list[str] = list(od.keys())
    assert insertion_order[0] == 'banana'
    assert insertion_order[1] == 'apple'
    assert insertion_order[2] == 'cherry'
    iterated: list[str] = list()
    for k in od:
        iterated.append(k)
    assert iterated[0] == 'banana'
    assert iterated[1] == 'apple'
    assert iterated[2] == 'cherry'
    vals: list[int] = list(od.values())
    assert vals[0] == 2
    assert vals[1] == 1
    assert vals[2] == 3
    pairs: list[tuple[str, int]] = list(od.items())
    assert pairs[0][0] == 'banana'
    assert pairs[0][1] == 2
    assert pairs[2][0] == 'cherry'
    od['banana'] = 99
    assert od['banana'] == 99
    keys_after_reinsert: list[str] = list(od.keys())
    assert keys_after_reinsert[0] == 'banana'
    assert keys_after_reinsert[1] == 'apple'
    assert keys_after_reinsert[2] == 'cherry'
    od.__delitem__('apple')
    assert len(od) == 2
    assert not od.__contains__('apple')
    keys_after_delete: list[str] = list(od.keys())
    assert keys_after_delete[0] == 'banana'
    assert keys_after_delete[1] == 'cherry'
    od['apple'] = 1
    od.move_to_end('banana')
    keys_after_move: list[str] = list(od.keys())
    assert keys_after_move[0] == 'cherry'
    assert keys_after_move[1] == 'apple'
    assert keys_after_move[2] == 'banana'
    od.move_to_end('apple', False)
    keys_after_move_front: list[str] = list(od.keys())
    assert keys_after_move_front[0] == 'apple'
    assert keys_after_move_front[1] == 'cherry'
    assert keys_after_move_front[2] == 'banana'
    last_item: tuple[str, int] = od.popitem()
    assert last_item[0] == 'banana'
    assert len(od) == 2
    first_item: tuple[str, int] = od.popitem(False)
    assert first_item[0] == 'apple'
    assert len(od) == 1
    remaining: OrderedDict[str, int] = OrderedDict()
    remaining['only'] = 42
    assert remaining.get('only', 0) == 42
    assert remaining.get('missing', -1) == -1
    assert repr(remaining) == "OrderedDict({'only': 42})"


# ---- frozenset_basic ----

fs: frozenset[int] = frozenset({1, 2, 3, 2, 1})


def test_frozenset_basic() -> None:
    assert len(fs) == 3
    assert 2 in fs
    assert 9 not in fs
    total = 0
    for x in fs:
        total += x
    assert total == 6
    empty: frozenset[int] = frozenset()
    assert len(empty) == 0
    assert 1 not in empty
    names: frozenset[str] = frozenset({'a', 'b', 'c'})
    assert len(names) == 3
    assert 'a' in names
    assert 'z' not in names


# ---- custom_hash_eq_dict_set ----

class Point:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def __hash__(self) -> int:
        return self.x * 1000003 + self.y

    def __eq__(self, other: Point) -> bool:
        return self.x == other.x and self.y == other.y


class PlainBox:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


p1: Point = Point(3, 4)


p2: Point = Point(3, 4)


p3: Point = Point(5, 6)


d: dict[Point, int] = dict()


def test_custom_hash_eq_dict_set() -> None:
    d[p1] = 100
    assert d[p2] == 100
    assert p2 in d
    assert p3 not in d
    d[p2] = 200
    assert d[p1] == 200
    assert len(d) == 1
    s: set[Point] = {p1, p2, p3}
    assert len(s) == 2
    assert p1 in s
    assert p3 in s
    b1: PlainBox = PlainBox(9)
    b2: PlainBox = PlainBox(9)
    box_set: set[PlainBox] = {b1, b2}
    assert len(box_set) == 2
    assert b1 in box_set
    assert b2 in box_set
    box_dict: dict[PlainBox, int] = dict()
    box_dict[b1] = 1
    box_dict[b2] = 2
    assert len(box_dict) == 2
    assert box_dict[b1] == 1
    assert box_dict[b2] == 2


def test_mixed_number_list_equality() -> None:
    f: float = 44.5
    xs: list[float] = [44.5, 3.0]
    assert xs == [f, 3]
    assert not (xs != [f, 3])
    assert xs != [f, 4]
    assert [f, 3] == xs
    ys: list[int] = [1, 2]
    assert ys == [1.0, 2]
    assert not ([1, 2.5] == ys)


@value_type
class _Point:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y


def test_value_type_without_eq_in_list() -> None:
    pts: list[_Point] = [_Point(1, 2)]
    pts.append(_Point(3, 4))
    assert len(pts) == 2
    assert pts[1].y == 4
    assert not (_Point(1, 2) in pts)
    assert pts.count(_Point(3, 4)) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_mixed_number_list_equality, test_mixed_number_list_equality.__name__)
    registry.add_test_method(test_value_type_without_eq_in_list, test_value_type_without_eq_in_list.__name__)
    registry.add_test_method(test_list_basic, test_list_basic.__name__)
    registry.add_test_method(test_list_slicing, test_list_slicing.__name__)
    registry.add_test_method(test_list_sort, test_list_sort.__name__)
    registry.add_test_method(test_dict_basic, test_dict_basic.__name__)
    registry.add_test_method(test_collection_literals, test_collection_literals.__name__)
    registry.add_test_method(test_collections_aliasing, test_collections_aliasing.__name__)
    registry.add_test_method(test_literal_sets, test_literal_sets.__name__)
    registry.add_test_method(test_membership_testing, test_membership_testing.__name__)
    registry.add_test_method(test_ordered_dict_basic, test_ordered_dict_basic.__name__)
    registry.add_test_method(test_frozenset_basic, test_frozenset_basic.__name__)
    registry.add_test_method(test_custom_hash_eq_dict_set, test_custom_hash_eq_dict_set.__name__)
