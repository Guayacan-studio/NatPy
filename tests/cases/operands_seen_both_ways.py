# natpy-test: kind=case expect=run
# summary: a None sought in tuples and object lists, objects without an order, a property that gives a function read
#   twice, a nullable default of max(), and the defaults of a call that selects an overload
# exercises: 03-semantics/operators-dunders.md, 03-semantics/functions-and-calls.md, 01-type-system/unions.md
from typing import Callable

from test_registry import ITestRegistry


class Plain:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class LikesNone:
    yes: bool

    def __init__(self, yes: bool) -> None:
        self.yes = yes

    def __eq__(self, other: object | None) -> bool:
        return other is None and self.yes


def test_none_inside() -> None:
    p: Plain | None = Plain(1)
    q: Plain | None = None
    pair: tuple[Plain | None, int] = (p, 2)
    gap: tuple[Plain | None, int] = (q, 2)
    assert None not in pair
    assert None in gap
    yes: LikesNone | None = LikesNone(True)
    no: LikesNone | None = LikesNone(False)
    assert None in (yes, 1)
    assert None not in (no, 1)
    objs: list[object | None] = [LikesNone(True)]
    more: list[object | None] = [LikesNone(False)]
    assert None in objs
    assert None not in more
    assert objs.count(None) == 1
    assert more.count(None) == 0


def test_orders() -> None:
    mixed: list[object] = [1, "a"]
    other: list[object] = ["a", 1]
    refused = False
    try:
        assert mixed < other
    except TypeError:
        refused = True
    assert refused


class Bag[T: list[int]]:
    total: int

    def __init__(self, xs: T) -> None:
        n = 0
        try:
            for x in xs:
                n += x
        finally:
            self.total = n


class Holder:
    calls: int

    def __init__(self) -> None:
        self.calls = 0

    @property
    def fn(self) -> Callable[[int], int]:
        self.calls += 1
        return twice


def twice(x: int) -> int:
    return x * 2


def test_callables() -> None:
    h = Holder()
    assert h.fn == h.fn
    assert h.calls == 2


def union(a: int | str, b: Plain | None = None, c: list[int] = []) -> int:
    return len(c) + (0 if b is None else b.n)


def test_biggest() -> None:
    xs = [3, 1, 2]
    d: int | None = 4
    assert max([x for x in xs if x > 5], default=d) == 4


def test_defaults() -> None:
    assert (union(1), union("a"), union(1, Plain(3)), union("b", None, [1])) == (0, 0, 3, 1)
    assert Bag([1, 2, 3]).total == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_none_inside, test_none_inside.__name__)
    registry.add_test_method(test_orders, test_orders.__name__)
    registry.add_test_method(test_callables, test_callables.__name__)
    registry.add_test_method(test_biggest, test_biggest.__name__)
    registry.add_test_method(test_defaults, test_defaults.__name__)
