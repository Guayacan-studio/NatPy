# natpy-test: kind=case expect=run
# summary: class values read from containers and fields and chosen by a ternary, isinstance with a class expression,
#   generators yielding every kind of value, displays spread, inserted and bound by partial, defaults left out in
#   generic bodies, a walrus in a lambda, None as a type argument
# exercises: 01-type-system/generics.md, 01-type-system/runtime-type-info.md, 02-runtime-library/collections.md, 03-semantics/control-flow.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from functools import partial

from test_registry import ITestRegistry


class Shape:
    n: int = 1


class Square(Shape):
    pass


class Circle(Shape):
    pass


def chosen(b: bool = True) -> bool:
    return b


class Tagged:
    kind: type[Shape]

    def __init__(self, kind: type[Shape]) -> None:
        self.kind = kind


def default_kind(q: type[Shape] = Circle if chosen() else Square) -> str:
    return q.__name__


def test_class_values() -> None:
    xs: list[type[Shape]] = [Circle, Square]
    by_name: dict[str, type[Shape]] = {"v": Square}
    assert xs[0].__name__ == "Circle" and xs[0] == Circle and by_name["v"].__name__ == "Square"
    x: type[Shape] = Square
    v: type[Shape] = x if chosen(False) else Circle
    w = Square if chosen(False) else Circle
    assert v.__name__ == "Circle" and w.__name__ == "Circle" and default_kind() == "Circle"
    k = Tagged(Square)
    s: Shape = Circle()
    assert isinstance(Square(), xs[1]) and not isinstance(s, k.kind) and not isinstance(s, by_name["v"])
    errors: dict[str, type[Exception]] = {"v": ValueError}
    e: Exception = ValueError("a")
    assert isinstance(e, errors["v"])
    xs.insert(0, Square)
    assert [c.__name__ for c in xs] == ["Square", "Circle", "Square"]


def dicts() -> Iterator[dict[str, list[int]]]:
    yield {"b": []}
    yield {}


def callables() -> Iterator[Callable[[int], object]]:
    yield str


def count(n: int) -> Iterator[int]:
    yield from range(n)


def iterators() -> Iterator[Iterator[int]]:
    yield count(3)
    yield iter([1])


def test_yielded_values() -> None:
    assert list(dicts()) == [{"b": []}, {}] and [f(3) == "3" for f in callables()] == [True]
    assert [list(it) for it in iterators()] == [[0, 1, 2], [1]]


HANDLERS: dict[str, Callable[[int], int]] = {}


def install() -> None:
    global HANDLERS
    HANDLERS = {"l": lambda z: z - 1, "m": lambda z: z * 2}


def sizes(a: list[tuple[str, int | None]], b: list[float]) -> float:
    return len(a) + sum(b)


def names() -> set[str]:
    return {"a"}


def test_displays_in_their_slots() -> None:
    assert partial(sizes, [("a", None)], [1])() == 2.0
    v: list[int | None] = [1, *[None]]
    w: list[tuple[str, int | None]] = [("b", 2), *[("a", None)]]
    r: list[Iterable[int]] = [[1, 2], range(3)]
    f: list[frozenset[str]] = []
    f.insert(0, frozenset())
    assert v == [1, None] and len(w) == 2 and [list(x) for x in r] == [[1, 2], [0, 1, 2]] and f == [frozenset()]
    install()
    assert HANDLERS["l"](1) == 0 and HANDLERS["m"](4) == 8 and (names() or set()) == {"a"}


def later(b: bool = True) -> bool:
    return b


def calls_a_default[T](a: T) -> int:
    return 5 if later() else 0


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def asks(self) -> bool:
        return later()


def is_none[T](a: T | None) -> bool:
    return a is None


def count_of[T](xs: list[T | None]) -> int:
    return len(xs)


def inc(i: int) -> int:
    return i + 1


def test_generics_and_lambdas() -> None:
    text: str | None = None
    assert count_of([None]) == 1 and calls_a_default(3) == 5 and Box(1).asks() and is_none(None) and is_none(text) and not is_none("a")
    long: Callable[[str], int] = lambda s: n if (n := len(s)) > 2 else 0
    assert long("abc") == 3 and long("a") == 0 and Box(inc).v(1) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_class_values, test_class_values.__name__)
    registry.add_test_method(test_yielded_values, test_yielded_values.__name__)
    registry.add_test_method(test_displays_in_their_slots, test_displays_in_their_slots.__name__)
    registry.add_test_method(test_generics_and_lambdas, test_generics_and_lambdas.__name__)
