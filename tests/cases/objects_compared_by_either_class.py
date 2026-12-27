# natpy-test: kind=case expect=run
# summary: comparisons of objects ask the class that has an answer: the right operand's `__eq__` where the left one has none, an ordering held as an object, sequences whose items are typed differently
# exercises: 03-semantics/operators-dunders.md
from __future__ import annotations

from typing import Sequence

from test_registry import ITestRegistry


class E:
    def __eq__(self, o: object) -> bool:
        return isinstance(o, int) and o == 3
    def __hash__(self) -> int:
        return 3


class No:
    def __eq__(self, o: object) -> bool:
        return False


class F:
    pass


class V:
    x: int
    def __init__(self, x: int) -> None:
        self.x = x
    def __lt__(self, o: V) -> bool:
        return self.x < o.x


class W(V):
    pass


class Animal:
    pass


class Dog(Animal):
    pass


class AtMost(V):
    def __le__(self, o: V) -> bool:
        return self.x <= o.x


class AtLeast:
    def __ge__(self, o: object) -> bool:
        return True


def order(a: object, b: object) -> str:
    try:
        return f"{a < b} {a > b}"
    except TypeError as e:
        return str(e)


def below(a: object, b: object) -> str:
    try:
        return f"{a <= b}"
    except TypeError as e:
        return str(e)


def same(a: object, b: object) -> str:
    return f"{a == b} {b == a} {a != b}"


def swap[T](a: T, b: T) -> tuple[T, T]:
    return b, a


class Admits:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def __lt__(self, o: Admits | None) -> bool:
        return o is None or self.v < o.v

    def __gt__(self, o: Admits | None) -> bool:
        return o is not None and self.v > o.v

    def __ge__(self, o: str | None) -> bool:
        return o is None

    def __add__(self, o: int | None) -> int:
        return self.v + (o if o is not None else 100)

    def __radd__(self, o: int | None) -> int:
        return self.v + (o if o is not None else 1000)

    def __mul__(self, o: Admits | None) -> int:
        return self.v if o is None else self.v * o.v

    def __truediv__(self, o: float | None) -> float:
        return 0.5 if o is None else o


def test_none_as_an_operand() -> None:
    a = Admits(2)
    n: Admits | None = None
    assert a < None and a < n and not (a > None) and not (None < a) and None > a and a >= None
    assert a + None == 102 and None + a == 1002 and a + 1 == 3 and a * None == 2 and a * a == 4 and a / None == 0.5


def test_objects_that_differ() -> None:
    assert below(AtMost(1), AtMost(2)) == "True" and below(AtMost(3), AtMost(2)) == "False"
    assert below(1, AtLeast()) == "True"
    a: list[Animal] = [Dog()]
    assert same([Dog()], a) == "False False True" and same([1, 2], [1.0]) == "False False True"
    assert same([(1, "a")], [(1.0, "b")]) == "False False True" and same([(1, "a")], [(1.0, "a")]) == "True True False"
    assert same({1: 2}, {"a": 2}) == "False False True"


def test_sorting_beside_a_function_named_swap() -> None:
    items = [V(2), V(1), V(3)]
    items.sort(key=lambda v: v.x)
    first, second = swap(items[0], items[1])
    assert [first.x, second.x] == [2, 1] and [v.x for v in items] == [1, 2, 3]


def test_objects_compared() -> None:
    e = E()
    three: object = 3
    items: list[object] = ["s", 3, F()]
    print(same(3, e), same(4, e), same("s", e), same(F(), e), same(No(), e))
    print(e in items, items.index(e), items.count(e), [three] == items[1:2], items == ["s", e, items[2]])
    keyed: dict[object, int] = {e: 1}
    print(keyed.get(3), keyed.get(4))
    v = V(1)
    o: object = V(2)
    print(v < o, v > o, order(V(1), W(2)), order(W(3), V(1)), order(1, "a"), order(1, 2.5), below(v, o))
    d = [Dog()]
    a: list[Animal] = [d[0]]
    s: Sequence[Animal] = a
    t: Sequence[Dog] = d
    print(s == t, t == s, same(a, d), same([1, 2], [1.0, 2.0]), same([1], [True]), same([(1, "a")], a))
    p: list[object | None] = [(1, "a"), None]
    q: list[tuple[int, str] | None] = [(1, "a"), None]
    print(same(p, q), same([[1]], p), same([1], (1,)), same([], a), same([d], [a]))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_objects_that_differ, test_objects_that_differ.__name__)
    registry.add_test_method(test_objects_compared, test_objects_compared.__name__)
    registry.add_test_method(test_sorting_beside_a_function_named_swap, test_sorting_beside_a_function_named_swap.__name__)
    registry.add_test_method(test_none_as_an_operand, test_none_as_an_operand.__name__)
