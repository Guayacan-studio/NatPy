# natpy-test: kind=case expect=run
# summary: sorting a list of @value_type records -- list.sort(key=...) and sorted(key=...) with reverse=True
#   and stable ties order by the key's results and never compare the records themselves, so a frozen dataclass
#   without order=True sorts by a field; order=True or a user __lt__ sorts with no key, also inside tuples;
#   a key that is None only at run time raises CPython's TypeError, and only once two records must be compared
# exercises: 05-stdlib/builtins.md, 02-runtime-library/collections.md, 01-type-system/value-vs-reference.md
from __future__ import annotations
from collections.abc import Callable
from dataclasses import dataclass
from test_registry import ITestRegistry
from natpy import value_type


@dataclass(frozen=True)
@value_type
class P:
    x: float
    y: float
    tag: int


@dataclass(frozen=True, order=True)
@value_type
class Ordered:
    a: int
    b: float


@dataclass(frozen=True)
@value_type
class ByLt:
    v: int

    def __lt__(self, other: ByLt) -> bool:
        return self.v > other.v


def by_y(p: P) -> float:
    return p.y


def xs(items: list[P]) -> list[float]:
    return [p.x for p in items]


def sample() -> list[P]:
    return [P(1.0, 3.0, 0), P(2.0, 1.0, 1), P(3.0, 2.0, 2), P(4.0, 1.0, 3)]


def test_sort_key_lambda_and_function() -> None:
    l = sample()
    l.sort(key=lambda p: p.y)
    assert xs(l) == [2.0, 4.0, 3.0, 1.0]  # stable: the two y == 1.0 keep their order
    l = sample()
    l.sort(key=by_y)
    assert xs(l) == [2.0, 4.0, 3.0, 1.0]


def test_sort_key_reverse_is_stable() -> None:
    l = sample()
    l.sort(key=lambda p: p.y, reverse=True)
    assert xs(l) == [1.0, 3.0, 2.0, 4.0]
    l.sort(key=lambda p: p.x, reverse=True)
    assert xs(l) == [4.0, 3.0, 2.0, 1.0]


def test_sort_key_returning_a_tuple() -> None:
    l = sample()
    l.sort(key=lambda p: (p.y, -p.tag))
    assert xs(l) == [4.0, 2.0, 3.0, 1.0]


def test_sorted_with_key() -> None:
    l = sample()
    s = sorted(l, key=lambda p: p.y)
    assert xs(s) == [2.0, 4.0, 3.0, 1.0]
    r = sorted(l, key=lambda p: p.x, reverse=True)
    assert xs(r) == [4.0, 3.0, 2.0, 1.0]
    assert xs(l) == [1.0, 2.0, 3.0, 4.0]  # sorted() leaves its argument alone


def test_sort_orderable_value_types_without_key() -> None:
    o: list[Ordered] = [Ordered(2, 1.0), Ordered(1, 5.0), Ordered(2, 0.5)]
    o.sort()
    assert [(e.a, e.b) for e in o] == [(1, 5.0), (2, 0.5), (2, 1.0)]
    o.sort(reverse=True)
    assert [(e.a, e.b) for e in o] == [(2, 1.0), (2, 0.5), (1, 5.0)]
    lt: list[ByLt] = [ByLt(1), ByLt(3), ByLt(2)]
    assert [e.v for e in sorted(lt)] == [3, 2, 1]
    pairs: list[tuple[Ordered, int]] = [(Ordered(3, 0.0), 0), (Ordered(1, 0.0), 1)]
    pairs.sort()
    assert [p[1] for p in pairs] == [1, 0]


def sort_maybe_keyed(items: list[P], key: Callable[[P], float] | None) -> str:
    try:
        items.sort(key=key)
    except TypeError as e:
        return str(e)
    return "sorted"


def sort_by[K](items: list[P], key: Callable[[P], K]) -> str:
    try:
        items.sort(key=key)
    except TypeError as e:
        return str(e)
    return "sorted"


def test_keys_without_an_order() -> None:
    assert sort_by(sample(), by_y) == "sorted"
    assert sort_by(sample(), lambda p: p) == "'<' not supported between instances of 'P' and 'P'"
    assert sort_by([P(1.0, 1.0, 0)], lambda p: p) == "sorted"


def test_runtime_none_key_raises_type_error() -> None:
    assert sort_maybe_keyed(sample(), by_y) == "sorted"
    assert sort_maybe_keyed(sample(), None) == "'<' not supported between instances of 'P' and 'P'"
    # Fewer than two records compare nothing, so nothing raises -- as in CPython.
    assert sort_maybe_keyed([P(1.0, 1.0, 0)], None) == "sorted"
    assert sort_maybe_keyed([], None) == "sorted"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_sort_key_lambda_and_function, test_sort_key_lambda_and_function.__name__)
    registry.add_test_method(test_sort_key_reverse_is_stable, test_sort_key_reverse_is_stable.__name__)
    registry.add_test_method(test_sort_key_returning_a_tuple, test_sort_key_returning_a_tuple.__name__)
    registry.add_test_method(test_sorted_with_key, test_sorted_with_key.__name__)
    registry.add_test_method(test_sort_orderable_value_types_without_key,
                             test_sort_orderable_value_types_without_key.__name__)
    registry.add_test_method(test_keys_without_an_order, test_keys_without_an_order.__name__)
    registry.add_test_method(test_runtime_none_key_raises_type_error, test_runtime_none_key_raises_type_error.__name__)
