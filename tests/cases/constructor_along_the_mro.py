# natpy-test: kind=case expect=run
# summary: which constructor a class runs, found along its MRO: an `__init__` or a dataclass's fields that come from a
#   second base, `@dataclass(init=False)` over either, and a dataclass over a base that takes only some of its fields;
#   and a function by name as a keyword-only argument
# exercises: 01-type-system/classes-inheritance.md §4a, 03-semantics/functions-and-calls.md §9a

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from test_registry import ITestRegistry


class Shape:
    def area(self) -> int:
        return 1


class Tag:
    t: str

    def __init__(self, a: int = 1, b: int = 2, *, c: str = "x") -> None:
        self.t = f"{a} {b} {c}"


class Both(Shape, Tag):
    pass


class Via(Shape, Tag):
    def __init__(self) -> None:
        super().__init__(b=7)


class Holder[T]:
    held: T
    times: int

    def __init__(self, held: T, m: int = 1) -> None:
        self.held = held
        self.times = m


class HoldInt(Shape, Holder[int]):
    pass


def test_init_of_the_second_base() -> None:
    assert Both().t == "1 2 x" and Both(b=3).t == "1 3 x" and Both(b=3, c="q").t == "1 3 q"
    assert Via().t == "1 7 x" and Via().area() == 1
    assert HoldInt(3, m=2).times == 2 and HoldInt(4).held == 4


@dataclass
class Point:
    x: int = 1
    y: int = 2


class Dotted(Shape, Point):
    pass


@dataclass
class Pair[T]:
    a: T
    b: T | None = None
    c: int = 4


class PairInt(Shape, Pair[int]):
    pass


def test_dataclass_of_the_second_base() -> None:
    assert (Dotted(y=5).x, Dotted(y=5).y) == (1, 5)
    pair = PairInt(3, c=2)
    assert pair.a == 3 and pair.b is None and pair.c == 2


@dataclass(init=False)
class LatePoint(Point):
    z: int = 9


@dataclass(init=False)
class LateTag(Tag):
    z: int = 9


@dataclass
class OverTag(LateTag):
    w: int = 1


def test_dataclass_without_its_own_init() -> None:
    late = LatePoint(y=6)
    assert (late.x, late.y, late.z) == (1, 6, 9)
    tag = LateTag(b=6)
    assert tag.t == "1 6 x" and tag.z == 9
    over = OverTag(4, 5)
    assert over.z == 4 and over.w == 5


@dataclass
class First:
    a: int
    f: list[int] = field(default_factory=list)


@dataclass(init=False)
class Middle(First):
    b: int = 3


@dataclass
class Last(Middle):
    z: int = 1


@dataclass
class ByHand:
    x: int = 1

    def __init__(self) -> None:
        self.x = 8


@dataclass
class OverByHand(ByHand):
    y: int = 2


class Relay(Last):
    def __init__(self) -> None:
        super().__init__(5, [6], 7, 8)


def test_fields_a_base_does_not_take() -> None:
    assert str(Last(1, [2], 5, 6)) == "Last(a=1, f=[2], b=5, z=6)"
    assert Last(1).b == 3
    assert str(OverByHand(5, 6)) == "OverByHand(x=5, y=6)" and OverByHand().x == 1
    relay = Relay()
    assert (relay.a, relay.f, relay.b, relay.z) == (5, [6], 7, 8)


def same[T](x: T) -> T:
    return x


def numbers(n: int) -> Iterator[int]:
    yield n
    yield n + 1


def apply(x: int, *, f: Callable[[int], int]) -> int:
    return f(x)


def maybe(x: int, *, f: Callable[[int], int] | None = None) -> int:
    return 0 if f is None else f(x)


def total(x: int, *, f: Callable[[int], Iterator[int]]) -> int:
    return sum(f(x))


class Runner:
    def run(self, x: int, *, f: Callable[[int], int]) -> int:
        return f(x)


def test_function_as_keyword_only_argument() -> None:
    assert apply(3, f=same) == 3 and maybe(4, f=same) == 4 and maybe(1) == 0
    assert total(3, f=numbers) == 7
    assert Runner().run(5, f=same) == 5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_init_of_the_second_base, test_init_of_the_second_base.__name__)
    registry.add_test_method(test_dataclass_of_the_second_base, test_dataclass_of_the_second_base.__name__)
    registry.add_test_method(test_dataclass_without_its_own_init, test_dataclass_without_its_own_init.__name__)
    registry.add_test_method(test_fields_a_base_does_not_take, test_fields_a_base_does_not_take.__name__)
    registry.add_test_method(test_function_as_keyword_only_argument, test_function_as_keyword_only_argument.__name__)
