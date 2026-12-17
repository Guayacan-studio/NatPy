# natpy-test: kind=case expect=run
# summary: PEP 448 unpacking in container displays -- `*src` in list/set/tuple displays at any
#   position and any number of times, over every iterable shape (list, fixed and variable-length
#   tuple, set, dict keys, str, range, generator, a user Iterable[T] class, an Iterator), and
#   `**src` in dict displays over a dict or any Mapping; element order, evaluation order, element
#   type inference (None, object slots, use-site retargeting to a common base) and generic bodies.
# exercises: 02-runtime-library/collections.md, 02-runtime-library/tuple.md
from __future__ import annotations
from collections import OrderedDict
from typing import Iterable, Iterator, cast
from test_registry import ITestRegistry


class Shape:
    def area(self) -> int:
        return 0


class Square(Shape):
    side: int

    def __init__(self, side: int) -> None:
        self.side = side

    def area(self) -> int:
        return self.side * self.side


class Circle(Shape):
    def area(self) -> int:
        return 3


class Countdown(Iterable[int]):
    start: int

    def __init__(self, start: int) -> None:
        self.start = start

    def __iter__(self) -> Iterator[int]:
        n = self.start
        while n > 0:
            yield n
            n -= 1


def evens(limit: int) -> Iterator[int]:
    i = 0
    while i < limit:
        yield i
        i += 2


def total_area(shapes: Iterable[Shape]) -> int:
    total = 0
    for s in shapes:
        total += s.area()

    return total


def gather(*items: int) -> list[int]:
    return [0, *items, 99]


def concat[T](a: list[T], b: list[T]) -> list[T]:
    return [*a, *b]


trace: list[str] = []


def traced(tag: str, values: list[int]) -> list[int]:
    trace.append(tag)
    return values


def traced_int(tag: str, value: int) -> int:
    trace.append(tag)
    return value


class Group:
    members: list[Shape]

    def __init__(self, *members: Shape) -> None:
        self.members = [*members]

    def with_extra(self, *extra: Shape) -> int:
        return total_area([*self.members, *extra])


def test_list_display_unpacking_positions() -> None:
    rest: list[int] = [2, 3]
    assert [1, *rest] == [1, 2, 3]
    assert [*rest, 4] == [2, 3, 4]
    assert [*rest] == [2, 3]
    assert [*rest, *rest] == [2, 3, 2, 3]
    assert [0, *rest, 5, *[6, 7], 8] == [0, 2, 3, 5, 6, 7, 8]
    empty: list[int] = []
    assert [1, *empty, 2] == [1, 2]
    copied = [*rest]
    copied.append(9)
    assert rest == [2, 3]
    assert gather(5, 6) == [0, 5, 6, 99]
    assert gather() == [0, 99]


def test_list_display_unpacking_sources() -> None:
    pair: tuple[int, int] = (10, 20)
    assert [1, *pair] == [1, 10, 20]
    assert [*(1, 2, 3)] == [1, 2, 3]
    assert [*{5}] == [5]
    ages: dict[str, int] = {"ann": 30}
    assert [*ages] == ["ann"]
    assert [*"héllo"] == ["h", "é", "l", "l", "o"]
    assert [*range(3), 3] == [0, 1, 2, 3]
    r = range(5, 0, -2)
    assert [*r] == [5, 3, 1]
    assert [*evens(7)] == [0, 2, 4, 6]
    assert [*Countdown(3), 0] == [3, 2, 1, 0]
    assert [*ages.values()] == [30]
    assert [*b"AB"] == [65, 66]
    nested: list[list[int]] = [[1], *[[2, 3]], []]
    assert nested == [[1], [2, 3], []]


def test_list_display_unpacking_element_types() -> None:
    ints: list[int] = [1, 2]
    optional = [None, *ints]
    assert optional == [None, 1, 2]
    assert optional[0] is None
    words: list[str] = ["a", "b"]
    boxed: list[object] = [1, *words, *ints]
    assert len(boxed) == 5
    assert cast(str, boxed[1]) == "a"
    assert cast(int, boxed[4]) == 2
    squares: list[Square] = [Square(2), Square(3)]
    shapes: list[Shape] = [Circle(), *squares]
    assert len(shapes) == 3
    assert total_area(shapes) == 16
    assert total_area([Circle(), *squares, Circle()]) == 19
    assert concat([1], [2, 3]) == [1, 2, 3]
    assert concat(["x"], []) == ["x"]
    assert Group(Square(1), Circle()).with_extra(Square(2)) == 8


def test_set_display_unpacking() -> None:
    xs: list[int] = [3, 1, 3]
    s = {0, *xs, *range(2)}
    assert s == {0, 1, 3}
    assert len({*"aab"}) == 2


def test_tuple_display_unpacking() -> None:
    t: tuple[int, str] = (1, "b")
    fixed = (0, *t, 2.5)
    assert fixed == (0, 1, "b", 2.5)
    assert fixed[2] == "b"
    a, b, c, d = fixed
    assert b == 1 and c == "b" and d == 2.5
    assert (*t, *t) == (1, "b", 1, "b")
    xs: list[int] = [7, 8]
    var = (1, *xs)
    assert len(var) == 3
    assert var[2] == 8
    assert var == (1, 7, 8)
    first, second, third = var
    assert first + second + third == 16
    assert "%d-%s" % (*t,) == "1-b"
    assert "%d/%d/%d" % (1, *xs) == "1/7/8"
    assert 8 in (1, *xs)
    assert 5 not in (1, *xs)


def test_dict_display_unpacking() -> None:
    base: dict[str, int] = {"a": 1, "b": 2}
    extra: dict[str, int] = {"b": 20, "c": 30}
    merged = {**base, **extra}
    assert merged == {"a": 1, "b": 20, "c": 30}
    overridden = {**base, "a": 100}
    assert overridden["a"] == 100 and overridden["b"] == 2
    defaults = {"a": 0, "z": 26, **base}
    assert defaults == {"a": 1, "b": 2, "z": 26}
    ordered: OrderedDict[str, int] = OrderedDict()
    ordered["q"] = 5
    from_mapping = {"p": 4, **ordered}
    assert from_mapping == {"p": 4, "q": 5}
    boxed: dict[str, object] = {**base, "s": "text"}
    assert cast(str, boxed["s"]) == "text" and cast(int, boxed["b"]) == 2 and len(boxed) == 3
    copied = {**base}
    copied["a"] = -1
    assert base["a"] == 1


def test_display_unpacking_evaluation_order() -> None:
    trace.clear()
    values = [traced_int("a", 1), *traced("b", [2]), traced_int("c", 3), *traced("d", [4])]
    assert values == [1, 2, 3, 4]
    assert trace == ["a", "b", "c", "d"]
    trace.clear()
    t = (traced_int("x", 1), *traced("y", [2]))
    assert t == (1, 2)
    assert trace == ["x", "y"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_list_display_unpacking_positions, test_list_display_unpacking_positions.__name__)
    registry.add_test_method(test_list_display_unpacking_sources, test_list_display_unpacking_sources.__name__)
    registry.add_test_method(
        test_list_display_unpacking_element_types, test_list_display_unpacking_element_types.__name__
    )
    registry.add_test_method(test_set_display_unpacking, test_set_display_unpacking.__name__)
    registry.add_test_method(test_tuple_display_unpacking, test_tuple_display_unpacking.__name__)
    registry.add_test_method(test_dict_display_unpacking, test_dict_display_unpacking.__name__)
    registry.add_test_method(test_display_unpacking_evaluation_order, test_display_unpacking_evaluation_order.__name__)
