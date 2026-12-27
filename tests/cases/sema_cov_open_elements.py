# natpy-test: kind=case expect=run
# summary: Displays with an element whose type its neighbours say: None and [] next to a spread tuple, tuples joined slot by slot, calls that nothing gives a type argument
# exercises: 02-runtime-library/tuple.md, 01-type-system/generics.md, 02-runtime-library/collections.md
from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence

from test_registry import ITestRegistry


class A:
    pass


def is_one(s: str) -> bool:
    return len(s) == 1


def first(t: tuple[int | None, int, int]) -> int | None:
    return t[0]


def with_none(t: tuple[int, int]) -> tuple[int | None, int, int]:
    return (None, *t)


# A None or an empty display next to `*t` is built as the slot it stands in: the annotation's, the neighbour's, or
# `object | None`.
def test_open_items_beside_a_spread_tuple() -> None:
    t = (1, 2)
    xs = [3]
    a = (None, *t)
    b = (*t, None)
    c = (*xs, None)
    d = (None, *(None, 1))
    assert (str(a), str(b), str(c), str(d)) == ("(None, 1, 2)", "(1, 2, None)", "(3, None)", "(None, None, 1)")
    e: tuple[int | None, int, int] = (None, *t)
    f: tuple[list[int], int, int] = ([], *t)
    g: tuple[float, float, float] = (1, *t)
    f[0].append(4)
    assert e[0] is None and f == ([4], 1, 2) and g[1] / 2 == 0.5
    assert first((None, *t)) is None and first((5, *t)) == 5 and with_none(t) == (None, 1, 2)
    y: object = (None, *t)
    assert str(y) == "(None, 1, 2)" and str((*t, None) + (None, 1)) == "(1, 2, None, None, 1)"
    assert [x is None for x in (None, *t)] == [True, False, False]


def test_open_items_join_their_neighbours() -> None:
    t = (1, 2)
    xs = [3]
    ws = [(None, *t), (3, 1, 2)]
    vs = [([], *t), (xs, 1, 2)]
    us = [([1], *t), ([None], 1, 2)]
    assert (str(ws), str(vs), str(us)) == ("[(None, 1, 2), (3, 1, 2)]", "[([], 1, 2), ([3], 1, 2)]",
                                           "[([1], 1, 2), ([None], 1, 2)]")
    vs[1][0].append(4)
    assert xs == [3, 4]  # the list itself is in the display, not a copy
    m = (None, *t) if is_one("a") else (1, 2, 3)
    n = (*t, 1) if is_one("a") else (1, 2, None)
    assert m == (None, 1, 2) and n == (1, 2, 1)


# An arm that exists already cannot become what the other arm's None makes of the two.
def test_arms_that_cannot_take_a_none() -> None:
    xs = [3]
    ys = [("a", 1)]
    a = ([1] if is_one("ab") else xs) if is_one("a") else [None]
    d = ([1], xs) if is_one("a") else ([2], [None])
    e = (1, [(None, 1)]) if is_one("ab") else (2, ys)
    g = (1, ys) if is_one("a") else (2, [(None, 1)])
    assert (str(a), str(d), str(e), str(g)) == ("[3]", "([1], [3])", "(2, [('a', 1)])", "(1, [('a', 1)])")


def count[T](items: Iterable[T]) -> int:
    n = 0
    for _ in items:
        n += 1
    return n


def one_empty() -> Iterator[tuple[()]]:
    yield ()


# A generator of empty tuples is not itself an empty tuple.
def test_generators_of_empty_tuples() -> None:
    xs = [1, 2]
    assert count(() for x in xs) == 2 and count(one_empty()) == 1
    assert list(() for x in xs) == [(), ()] and len(set(one_empty())) == 1
    held: list[object] = list(one_empty())
    assert held == [()] and len(set(()) | set(one_empty())) == 1


def none_of[T]() -> list[T]:
    return []


def maybe[T](a: T | None = None) -> T | None:
    return a


def bounded[T: A](a: T | None = None) -> list[T]:
    return []


def constrained[T: (int, str)](a: T | None = None) -> list[T]:
    return []


class Keyed[T]:
    x: T

    def __init__(self, x: T) -> None:
        self.x = x

    def table[U](self) -> dict[T, U]:
        return {}

    def shown(self) -> str:
        return str(self.table())


# What no argument says a type for is instantiated by the parameter's bound, constraint or `object`, also as the argument
# of a lambda.
def test_calls_nothing_gives_a_type_argument() -> None:
    size = lambda s: len(s)
    length = lambda s: len(s)
    given = lambda s: s is not None
    same = lambda s: s
    assert length([]) == 0 and length([1]) == 1 and given(x for x in [1, 2])
    assert size(none_of()) == 0 and size([1, 2]) == 2 and f"{same(maybe())}" == "None"
    none_of()
    assert str({**{}}) == "{}"
    assert f"{none_of()} {bounded()} {constrained()} {maybe()}" == "[] [] [] None"
    assert Keyed(1).shown() == "{}" and str(Keyed("a").table()) == "{}"


class Holder[T]:
    v: T

    def __init__[V = int](self, x: T, y: V | None = None) -> None:
        self.v = x


class Noted[T]:
    v: T
    note: str

    def __init__[V](self, x: T, y: V) -> None:
        self.v = x
        self.note = str(y)


# The slot of a construction decides the class's type arguments; a type parameter of `__init__` keeps what the arguments
# say, or its default.
def test_slots_instantiate_constructions() -> None:
    h: Holder[float] = Holder(1)
    k: Noted[float] = Noted(3, "a")
    assert h.v / 2 == 0.5 and k.v / 2 == 1.5 and k.note == "a"


def fresh[T](t: tuple[()], x: T) -> set[T]:
    s: set[T] = set(t)
    s.add(x)
    return s


def fresh_returned[T](t: tuple[()], x: T) -> set[T]:
    return set(t)


# `set(t)` of an empty tuple holds what its slot says, a type parameter of the function included.
def test_containers_of_an_empty_tuple() -> None:
    t = ()
    a: set[int] = set(t)
    c: Iterable[int] = set(t)
    d: Sequence[int] = list(t)
    o: object = set(t)
    a.add(1)
    assert a == {1} and count(c) == 0 and len(d) == 0 and str(o) == "set()"
    assert fresh(t, 4) == {4} and len(fresh_returned(t, 4)) == 0
    assert {1} | set(t) == {1} and str({"x": 1} | dict(t)) == "{'x': 1}"


# What stands beside an empty container in an `or` says what it holds.
def test_an_empty_container_as_an_operand() -> None:
    xs = [3]
    d = {"a": 1}
    t = (1, 2)
    a = xs or list()
    b = list() or xs
    c = {1} or set()
    e = dict() or d
    f = t or dict()
    seen: Sequence[int] = xs
    g = list() or seen
    h = seen or list()
    assert g == h == [3]
    b.append(4)
    assert (a, b, c, e, len(f)) == ([3, 4], [3, 4], {1}, {"a": 1}, 2)


# Nothing says what an empty container iterates over: objects, of which there are none.
def test_iterations_over_nothing() -> None:
    assert {z: 1 for z in {}} == {} and len([z for z in set()]) == 0 and len({k: v for k, v in {}.items()}) == 0
    n = sum({}) + sum([])
    for _ in {}:
        n += 1
    for _ in dict():
        n += 1
    xs = [1]
    xs += {}
    xs.extend({})
    items: Iterable[int] = {}
    assert n == 0 and xs == [1] and count(items) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_open_items_beside_a_spread_tuple, test_open_items_beside_a_spread_tuple.__name__)
    registry.add_test_method(test_open_items_join_their_neighbours, test_open_items_join_their_neighbours.__name__)
    registry.add_test_method(test_arms_that_cannot_take_a_none, test_arms_that_cannot_take_a_none.__name__)
    registry.add_test_method(test_generators_of_empty_tuples, test_generators_of_empty_tuples.__name__)
    registry.add_test_method(test_calls_nothing_gives_a_type_argument, test_calls_nothing_gives_a_type_argument.__name__)
    registry.add_test_method(test_slots_instantiate_constructions, test_slots_instantiate_constructions.__name__)
    registry.add_test_method(test_an_empty_container_as_an_operand, test_an_empty_container_as_an_operand.__name__)
    registry.add_test_method(test_iterations_over_nothing, test_iterations_over_nothing.__name__)
    registry.add_test_method(test_containers_of_an_empty_tuple, test_containers_of_an_empty_tuple.__name__)
