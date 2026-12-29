# natpy-test: kind=case expect=run
# summary: `==` of two containers of different element types held as `object`, a class derived from `Mapping` or `Set`
#   compared by its items, and `keys()`, `values()` and `items()` as live, set-like views that can be read again
# exercises: 02-runtime-library/collections.md §6, 03-semantics/operators-dunders.md §8

from collections import OrderedDict
from collections.abc import ItemsView, Iterable, Iterator, KeysView, Mapping, Set, ValuesView
from typing import final

from test_registry import ITestRegistry


def obj_eq(a: object, b: object) -> bool:
    return (a == b) == (b == a) and (a == b)


def test_sequences_and_sets() -> None:
    none: list[int] = []
    ints: list[int] = [1, 2]
    assert obj_eq([], none) and obj_eq(ints, [1.0, 2.0]) and not obj_eq(ints, [1.0, 2.5])
    assert obj_eq([[1], [2]], [[1.0], [2.0]]) and not obj_eq(ints, (1, 2)) and not obj_eq(ints, {1, 2})
    boxed: set[object] = {2, 1}
    some: set[object] = {1, "a"}
    pairs: set[object] = {(1, 2), (1, 3)}
    assert obj_eq({1, 2}, boxed) and obj_eq(frozenset([1, 2]), boxed) and not obj_eq({1, 2}, some)
    assert not obj_eq({1, 2, 3}, boxed) and obj_eq({(1, 2), (1, 3)}, pairs)
    empties: set[object] = {()}
    assert obj_eq({()}, empties)


def test_mappings() -> None:
    d = {"a": 1, "b": 2}
    wide: dict[object, object] = {"b": 2.0, "a": 1}
    other: dict[object, object] = {"b": 2.5, "a": 1}
    short: dict[object, object] = {"a": 1}
    renamed: dict[object, object] = {"a": 1, "c": 2}
    assert obj_eq(d, wide) and not obj_eq(d, other) and not obj_eq(d, short) and not obj_eq(d, renamed)
    assert not obj_eq(d, {"a", "b"}) and not obj_eq(d, ["a", "b"])
    lists: dict[object, object] = {"a": [1.0]}
    assert obj_eq({"a": [1]}, lists)
    one: OrderedDict[str, int] = OrderedDict([("a", 1), ("b", 2)])
    same: OrderedDict[str, object] = OrderedDict([("a", 1), ("b", 2)])
    turned: OrderedDict[str, object] = OrderedDict([("b", 2), ("a", 1)])
    assert obj_eq(one, same) and not obj_eq(one, turned) and obj_eq(one, wide) and obj_eq(turned, d)


class Table(Mapping[str, int]):
    data: dict[str, int]

    def __init__(self, data: dict[str, int]) -> None:
        self.data = data

    def __getitem__(self, k: str) -> int:
        return self.data[k]

    def __iter__(self) -> Iterator[str]:
        return iter(self.data)

    def __len__(self) -> int:
        return len(self.data)


class Never(Table):
    def __eq__(self, other: object) -> bool:
        return False


class Evens(Set[int]):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __contains__(self, x: object) -> bool:
        return isinstance(x, int) and x % 2 == 0 and x < self.n

    def __iter__(self) -> Iterator[int]:
        return iter(range(0, self.n, 2))

    def __len__(self) -> int:
        return (self.n + 1) // 2


@final
class Broken(Mapping[str, int]):
    def __getitem__(self, k: str) -> int:
        raise ValueError("no items")

    def __iter__(self) -> Iterator[str]:
        return iter(["a"])

    def __len__(self) -> int:
        return 1


# Comparing two of them reads their items, which may raise.
def same_broken(a: Broken, b: Broken) -> bool:
    return a == b


def test_classes_of_the_user() -> None:
    t = Table({"a": 1})
    assert t == {"a": 1} and {"a": 1} == t and t == Table({"a": 1}) and t != {"a": 2} and not t != {"a": 1}
    assert obj_eq(t, {"a": 1}) and not obj_eq(t, [1]) and t in [Table({"a": 1})]
    maybe: Table | None = None
    assert maybe != t and t is not None
    n = Never({"a": 1})
    assert n != {"a": 1} and {"a": 1} != n
    assert Evens(5) == {0, 2, 4} and {0, 2, 4} == Evens(5) and Evens(5) != {0, 2} and obj_eq(Evens(3), {0, 2})
    try:
        same_broken(Broken(), Broken())
        assert False
    except ValueError as e:
        assert str(e) == "no items"


def lengths(k: KeysView[str], v: ValuesView[int], i: ItemsView[str, int]) -> int:
    return len(k) * 100 + len(v) * 10 + len(i)


def check_views(m: Mapping[str, int]) -> None:
    ks = m.keys()
    vs = m.values()
    pairs = m.items()
    assert sorted(ks) == ["a", "b"] and sorted(ks) == ["a", "b"]
    assert sorted(vs) == [1, 2] and sorted(vs) == [1, 2]
    assert sorted(pairs) == [("a", 1), ("b", 2)] and sorted(pairs) == [("a", 1), ("b", 2)]


def test_views() -> None:
    d = {"a": 1}
    e = {"a": 2}
    ks = d.keys()
    vs = d.values()
    pairs = d.items()
    assert ks == e.keys() and ks == {"a"} and {"a"} == ks and ks != {"b"} and pairs != e.items() and pairs == {("a", 1)}
    assert list(ks) == ["a"] and list(ks) == ["a"] and "a" in ks and "b" not in ks and 1 in vs and 5 not in vs
    assert ("a", 1) in pairs and ("a", 2) not in pairs
    assert str(ks) == "dict_keys(['a'])" and str(vs) == "dict_values([1])" and str(pairs) == "dict_items([('a', 1)])"
    d["b"] = 2
    assert len(ks) == 2 and sorted(vs) == [1, 2] and lengths(d.keys(), d.values(), d.items()) == 222
    texts: list[str] = []
    for k, v in pairs:
        texts.append(k * v)
    for pair in pairs:
        texts.append(pair[0])
    texts += [k * v for k, v in pairs] + [str(v) for v in vs] + [k for k in ks]
    assert sorted(texts) == ["1", "2", "a", "a", "a", "a", "b", "b", "bb", "bb"]
    assert ks != set() and frozenset(ks) != set() and dict[str, int]().keys() == set()
    assert ks & {"b", "c"} == {"b"} and ks - e.keys() == {"b"} and ks | ["z"] == {"a", "b", "z"} and ks ^ {"a"} == {"b"}
    assert ks.isdisjoint(["q"]) and not ks.isdisjoint(["a"])
    assert e.keys() < ks and not ks < ks and ks <= ks and not ks <= e.keys()
    assert ks > e.keys() and not ks > ks and ks >= ks and not e.keys() >= ks
    assert not ks < {"q", "r", "s"} and not ks > {"q"} and not ks <= {"q", "r"} and not ks >= {"q", "r"}
    lists = {"a": [1]}
    assert lists.items() == {"a": [1]}.items() and lists.items() != {"a": [2]}.items()
    # `Evens` declares no ordering here, so the view on the right answers.
    evens = {0: "", 2: "", 4: ""}.keys()
    assert Evens(4) <= evens and not Evens(8) <= evens and Evens(4) < evens and not Evens(6) < evens
    assert Evens(8) >= evens and not Evens(4) >= evens and Evens(8) > evens and not Evens(6) > evens
    check_views(d)
    check_views(Table(d))
    o = OrderedDict([("a", 1), ("b", 2)])
    check_views(o)
    assert list(o.keys()) == ["a", "b"] and o.keys() == d.keys()


def same_table(a: Mapping[str, object] | None, b: Mapping[str, object] | None) -> bool:
    return a == b


def test_views_of_a_mapping() -> None:
    m = Table({"a": 1})
    assert str(m.keys()).startswith("KeysView(") and str(m.values()).startswith("ValuesView(")
    assert str(m.items()).startswith("ItemsView(")
    k: object = m.keys()
    i: object = m.items()
    assert k == {"a"} and i == {("a", 1)}
    whole: object = m
    nothing: object | None = None
    assert whole != nothing and not (nothing == whole)
    assert same_table(m, m) and same_table(None, None) and not same_table(m, None) and not same_table(None, m)
    entries = iter({"a": 1}.items())
    assert list(iter(entries)) == [("a", 1)]
    it: Iterable[str] = m.keys()
    assert next(iter(it)) == "a"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_sequences_and_sets, test_sequences_and_sets.__name__)
    registry.add_test_method(test_mappings, test_mappings.__name__)
    registry.add_test_method(test_classes_of_the_user, test_classes_of_the_user.__name__)
    registry.add_test_method(test_views, test_views.__name__)
    registry.add_test_method(test_views_of_a_mapping, test_views_of_a_mapping.__name__)
