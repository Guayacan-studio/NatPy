# natpy-test: kind=case expect=run
# summary: the dict/set/frozenset/OrderedDict method surface -- update/setdefault/popitem/
#          copy/|, the set-algebra update family, and frozenset's own-typed results
#          (`frozenset | set` is a frozenset); `set(x)`/`frozenset(x)` of a fixed tuple or a range
# exercises: 02-runtime-library/collections.md, 05-stdlib/scope-triage.md

from __future__ import annotations
from collections import OrderedDict
from typing import Mapping
from test_registry import ITestRegistry


class api__Base:
    pass


class api__Node(api__Base):
    pass


def api__replace(target: dict[str, int], source: Mapping[str, int]) -> None:
    target.clear()
    target.update(source)


def test_dict_update_shapes() -> None:
    d: dict[str, int] = {'stale': 0}
    src: dict[str, int] = {'a': 1, 'b': 2}
    api__replace(d, src)
    assert len(d) == 2
    assert d['a'] == 1 and d['b'] == 2
    d.update([('c', 3)])
    assert d['c'] == 3
    d.update(d=4)
    assert d['d'] == 4
    d.update()
    assert len(d) == 4
    other: dict[str, int] = {'a': 9}
    d.update(other)
    assert d['a'] == 9
    pairs: list[tuple[str, int]] = [('e', 5), ('f', 6)]
    d.update(pairs)
    assert d['e'] == 5 and d['f'] == 6


def test_dict_update_widens_elements() -> None:
    by_base: dict[str, api__Base] = {}
    nodes: dict[str, api__Node] = {'n': api__Node()}
    by_base.update(nodes)
    assert len(by_base) == 1
    by_base.update([('m', api__Node())])
    assert len(by_base) == 2


def test_dict_setdefault_popitem_copy() -> None:
    d: dict[str, int] = {'a': 1}
    assert d.setdefault('a', 9) == 1
    assert d.setdefault('b', 2) == 2
    assert d['b'] == 2
    copy: dict[str, int] = d.copy()
    copy['c'] = 3
    assert len(d) == 2
    assert len(copy) == 3
    single: dict[str, int] = {'only': 7}
    key, value = single.popitem()
    assert key == 'only'
    assert value == 7
    assert len(single) == 0


def test_dict_or_operators() -> None:
    a: dict[str, int] = {'x': 1, 'y': 2}
    b: dict[str, int] = {'y': 20, 'z': 3}
    merged: dict[str, int] = a | b
    assert len(merged) == 3
    assert merged['y'] == 20
    assert len(a) == 2
    a |= b
    assert len(a) == 3
    assert a['y'] == 20


def test_set_update_family() -> None:
    s: set[int] = {1, 2, 3}
    s.update([4], [5, 6])
    assert len(s) == 6
    s.difference_update([1, 2])
    assert len(s) == 4
    assert 1 not in s
    s.intersection_update([3, 4, 5])
    assert len(s) == 3
    s.symmetric_difference_update([5, 7])
    assert len(s) == 3
    assert 7 in s
    assert 5 not in s
    s.clear()
    assert len(s) == 0


def test_set_update_with_generator_and_subclass_elements() -> None:
    a = api__Node()
    b = api__Node()
    seen: set[api__Base] = set()
    children: list[api__Node] = [a, b]
    seen.update(x for x in children)
    assert len(seen) == 2
    seen.difference_update(x for x in [a])
    assert len(seen) == 1
    assert b in seen


def test_set_algebra_methods() -> None:
    a: set[int] = {1, 2, 3}
    b: set[int] = {3, 4}
    assert len(a.union(b, [5])) == 5
    assert len(a.intersection(b)) == 1
    assert len(a.difference(b)) == 2
    assert len(a.symmetric_difference(b)) == 3
    assert a.isdisjoint([9])
    assert not a.isdisjoint([1])
    assert a.issubset([1, 2, 3, 4])
    assert not a.issubset([1, 2])
    assert a.issuperset([1, 2])
    assert not a.issuperset([1, 9])
    assert len(a) == 3
    assert len(b) == 2


def test_set_pop_copy_and_ordering() -> None:
    s: set[int] = {1}
    assert s.pop() == 1
    assert len(s) == 0
    a: set[int] = {1, 2}
    c: set[int] = a.copy()
    c.add(3)
    assert len(a) == 2
    assert len(c) == 3
    assert a <= c
    assert a < c
    assert c > a
    assert c >= a
    assert not (c <= a)
    assert a == {1, 2}
    assert a != c


def test_set_in_place_operators() -> None:
    a: set[int] = {1, 2}
    a |= {3}
    assert len(a) == 3
    a &= {2, 3, 4}
    assert len(a) == 2
    a -= {2}
    assert len(a) == 1
    a ^= {3, 5}
    assert len(a) == 1
    assert 5 in a


def test_frozenset_results_keep_their_own_type() -> None:
    fs: frozenset[str] = frozenset({'es', 'fr'})
    both: frozenset[str] = fs | {'en'}
    assert len(both) == 3
    assert 'en' in both
    assert both == frozenset({'en', 'es', 'fr'})
    assert len(fs & {'es'}) == 1
    assert len(fs - {'es'}) == 1
    assert len(fs ^ {'es', 'de'}) == 2
    assert len(fs.union(['de'])) == 3
    assert len(fs.intersection(['fr'])) == 1
    assert len(fs.difference(['fr'])) == 1
    assert len(fs.symmetric_difference(['fr', 'de'])) == 2
    same: frozenset[str] = fs.copy()
    assert same == fs
    mixed: set[str] = {'es'} | fs
    assert len(mixed) == 2


def test_frozenset_is_hashable_and_set_mixes() -> None:
    fs: frozenset[int] = frozenset({1, 2})
    holder: set[frozenset[int]] = {fs}
    assert frozenset({2, 1}) in holder
    assert frozenset({3}) not in holder
    assert fs == {1, 2}
    assert fs.issubset({1, 2, 3})
    assert fs.isdisjoint({7})
    assert repr(frozenset[int]()) == 'frozenset()'
    assert repr(set[int]()) == 'set()'


def test_ordered_dict_surface() -> None:
    od = OrderedDict[str, int]()
    od['a'] = 1
    od['b'] = 2
    od['c'] = 3
    assert od.pop('a') == 1
    assert od.pop('zz', 9) == 9
    assert len(od) == 2
    assert od.setdefault('d', 4) == 4
    assert od.setdefault('d', 5) == 4
    od.update([('e', 5)])
    od.update(f=6)
    assert len(od) == 5
    copy = od.copy()
    assert len(copy) == 5
    key, value = od.popitem()
    assert key == 'f'
    assert value == 6
    first_key, first_value = od.popitem(False)
    assert first_key == 'b'
    assert first_value == 2
    od.move_to_end('c')
    keys: list[str] = []
    for k in od:
        keys.append(k)
    assert keys == ['d', 'e', 'c']
    reversed_keys: list[str] = []
    for k in reversed(od):
        reversed_keys.append(k)
    assert reversed_keys == ['c', 'e', 'd']
    assert copy == copy.copy()
    od.clear()
    assert len(od) == 0


def api__size(xs: set[object]) -> int:
    return len(xs)


def test_set_and_frozenset_of_tuples_and_ranges() -> None:
    assert sorted(set((3, 1, 2, 3))) == [1, 2, 3] and sorted(frozenset(range(3))) == [0, 1, 2]
    names = ("a", "b", "a")
    fs: frozenset[str] = frozenset(names)
    assert len(fs) == 2 and "b" in fs and frozenset(("a",)) == {"a"}
    mixed = set((1, "a"))
    assert 1 in mixed and "a" in mixed and len(mixed) == 2
    empty: set[int] = set(())
    empty.add(4)
    assert empty == {4} and len(frozenset(range(0))) == 0
    nodes = frozenset((api__Node(), api__Base()))
    assert len(nodes) == 2
    floats: frozenset[float] = frozenset((1.5, 2))
    assert 2.0 in floats and 1.5 in floats
    assert api__size(set((1, "a"))) == 2 and api__size(set(range(3))) == 3 and api__size(set([1, 2])) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dict_update_shapes, test_dict_update_shapes.__name__)
    registry.add_test_method(test_dict_update_widens_elements, test_dict_update_widens_elements.__name__)
    registry.add_test_method(test_dict_setdefault_popitem_copy, test_dict_setdefault_popitem_copy.__name__)
    registry.add_test_method(test_dict_or_operators, test_dict_or_operators.__name__)
    registry.add_test_method(test_set_update_family, test_set_update_family.__name__)
    registry.add_test_method(test_set_update_with_generator_and_subclass_elements,
                             test_set_update_with_generator_and_subclass_elements.__name__)
    registry.add_test_method(test_set_algebra_methods, test_set_algebra_methods.__name__)
    registry.add_test_method(test_set_pop_copy_and_ordering, test_set_pop_copy_and_ordering.__name__)
    registry.add_test_method(test_set_in_place_operators, test_set_in_place_operators.__name__)
    registry.add_test_method(test_frozenset_results_keep_their_own_type,
                             test_frozenset_results_keep_their_own_type.__name__)
    registry.add_test_method(test_frozenset_is_hashable_and_set_mixes,
                             test_frozenset_is_hashable_and_set_mixes.__name__)
    registry.add_test_method(test_ordered_dict_surface, test_ordered_dict_surface.__name__)
    registry.add_test_method(test_set_and_frozenset_of_tuples_and_ranges,
                             test_set_and_frozenset_of_tuples_and_ranges.__name__)
