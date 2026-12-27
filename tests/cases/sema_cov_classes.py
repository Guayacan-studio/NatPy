# natpy-test: kind=case expect=run
# summary: overrides, bases, iteration and class-level names in the shapes S4 accepts, run through base references
# exercises: 01-type-system/classes-inheritance.md, 03-semantics/generic-variance.md, 03-semantics/control-flow.md
from __future__ import annotations

import typing
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import ClassVar, Final, Never, Protocol, runtime_checkable

from natpy import __noexcept__, value_type
from test_registry import ITestRegistry

type Never2 = Never


class Animal:
    def name(self) -> str:
        return "animal"


class Cat(Animal):
    def name(self) -> str:
        return "cat"


class Rank(IntEnum):
    LOW = 1


class Source[T]:
    @abstractmethod
    def get(self) -> T: ...


class CatSource(Source[Cat]):
    def get(self) -> Cat:
        return Cat()


class Two[K, V]:
    @abstractmethod
    def first(self) -> K: ...

    @abstractmethod
    def second(self) -> V: ...


class TwoCats(Two[Cat, Cat]):
    def first(self) -> Cat:
        return Cat()

    def second(self) -> Cat:
        return Cat()


class Sink[T]:
    @abstractmethod
    def put(self, value: T) -> str: ...


class AnimalSink(Sink[Animal]):
    def put(self, value: Animal) -> str:
        return value.name()


class Returns:
    def problem(self) -> Exception:
        return ValueError("base")

    def lookup(self) -> LookupError:
        return KeyError("base")

    def kind(self) -> type[Animal]:
        return Animal

    def any_kind(self) -> type:
        return Animal

    def numbers(self) -> Iterable[int]:
        return [1]

    def span(self) -> Sequence[int]:
        return [1]

    def source(self) -> Source[Animal]:
        raise ValueError("base")

    def two(self) -> Two[Animal, Animal]:
        raise ValueError("base")

    def sink(self) -> Sink[Cat]:
        raise ValueError("base")

    def handler(self) -> Callable[[int], Animal]:
        return lambda n: Animal()

    def level(self) -> int:
        return 0

    def anything(self) -> object:
        return 1


class Problem(LookupError):
    pass


class Narrows(Returns):
    def problem(self) -> Problem:
        return Problem("narrow")

    def lookup(self) -> IndexError:
        return IndexError("narrow")

    def kind(self) -> type[Cat]:
        return Cat

    def any_kind(self) -> type[Cat]:
        return Cat

    def numbers(self) -> Iterable[Rank]:
        return [Rank.LOW]

    def span(self) -> range:
        return range(3)

    def source(self) -> Source[Cat]:
        return CatSource()

    def two(self) -> Two[Cat, Cat]:
        return TwoCats()

    def sink(self) -> Sink[Animal]:
        return AnimalSink()

    def handler(self) -> Callable[[int], Cat]:
        return lambda n: Cat()

    def level(self) -> bool:
        return True

    def anything(self) -> type[Cat]:
        return Cat


def test_narrowed_returns_through_the_base() -> None:
    r: Returns = Narrows()
    assert str(r.problem()) == "narrow"
    assert str(r.lookup()) == "narrow"
    assert r.kind() is Cat and r.any_kind() is Cat
    assert [int(n) for n in r.numbers()] == [1]
    assert list(r.span()) == [0, 1, 2]
    assert r.source().get().name() == "cat"
    assert r.two().first().name() == "cat" and r.two().second().name() == "cat"
    assert r.sink().put(Cat()) == "cat"
    assert r.handler()(1).name() == "cat"
    assert r.level() == 1 and r.anything() is Cat


class Holder[T: Animal]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def held(self) -> Animal:
        return Animal()


class HolderOfOwn[T: Animal](Holder[T]):
    def held(self) -> T:
        return self.value


class Flags:
    def check(self, *flags: int, strict: bool = False) -> int:
        return len(flags)

    def __call__(self, a: int, *, key: int = 1) -> int:
        return a + key


class WiderFlags(Flags):
    def check(self, *flags: object, strict: bool = False) -> int:
        return 10 + len(flags)

    def __call__(self, a: int, *, key: int = 1) -> int:
        return a * key


def test_wider_parameters() -> None:
    h: Holder[Cat] = HolderOfOwn[Cat](Cat())
    assert h.held().name() == "cat"
    f: Flags = WiderFlags()
    assert f.check(1, 2) == 12
    assert f(3, key=4) == 12
    assert f(3) == 3


class Lines:
    def __iter__(self, start: int = 5) -> Iterator[int]:
        yield start


class Handwritten:
    def __iter__(self) -> Iterator[int]:
        return iter([7, 8])


type Pairs[K, V] = Iterator[tuple[K, V]]
type Words = Iterator[str]


def words() -> Words:
    yield "a"
    yield "b"


def maybe_words(some: bool) -> Iterator[str] | None:
    yield "c"


class Table:
    def pairs(self) -> Pairs[str, int]:
        yield ("a", 1)
        yield ("b", 2)


def test_iteration() -> None:
    assert [n for n in Lines()] == [5]
    assert [n for n in Handwritten()] == [7, 8]
    assert [w.upper() for w in words()] == ["A", "B"]
    found = maybe_words(True)
    assert found is not None
    assert [w.upper() for w in found] == ["C"]
    total = 0
    text = ""
    for k, v in Table().pairs():
        text += k.upper()
        total += v + 1
    assert text == "AB" and total == 5


def gives_up() -> Never2:
    raise ValueError("up")


def positive(n: int) -> int:
    if n > 0:
        return n
    gives_up()


def test_alias_of_never() -> None:
    assert positive(3) == 3
    try:
        positive(0)
        assert False
    except ValueError as e:
        assert str(e) == "up"


@runtime_checkable
class Yields(Protocol):
    def emits(self) -> Iterator[int]:
        yield 1


class YieldsToo:
    def emits(self) -> Iterator[int]:
        yield 2


class YieldsMore(YieldsToo):
    pass


def is_yields(o: object) -> bool:
    return isinstance(o, Yields)


def test_runtime_protocol_of_a_generator() -> None:
    assert is_yields(YieldsToo())
    assert is_yields(YieldsMore())
    assert not is_yields(Animal())


class Private1:
    def __secret(self) -> int:
        return 1

    def first(self) -> int:
        return self.__secret()


class Private2:
    def __secret(self) -> str:
        return "two"

    def second(self) -> str:
        return self.__secret()


class BothPrivate(Private1, Private2):
    pass


class Named(ABC):
    def label(self) -> str:
        return "named"


class Labelled(ABC):
    def label(self) -> str:
        return "labelled"


class Chosen(Named, Labelled):
    pass


class Other(ABC):
    def other(self) -> int:
        return 1


class ChosenBelow(Chosen, Other):
    pass


class ChosenBelowToo(Other, Chosen):
    pass


@dataclass
class Post1:
    def __post_init__(self) -> None:
        LOG.append("post1")


@dataclass
class Post2:
    def __post_init__(self) -> None:
        LOG.append("post2")


@dataclass
class Posts(Post1, Post2):
    pass


LOG: list[str] = []


def test_members_of_two_bases() -> None:
    b = BothPrivate()
    assert b.first() == 1 and b.second() == "two"
    second: Labelled = ChosenBelow()
    assert second.label() == "named"
    second = ChosenBelowToo()
    assert second.label() == "named"
    LOG.clear()
    Posts()
    assert LOG == ["post1"]


class Start:
    count: int = 1


class Middle(Start):
    pass


class Restart(Middle):
    count = 2


class Typed[T]:
    value: T
    size: int

    def __init__(self, value: T) -> None:
        self.value = value


class TypedInt(Typed[int]):
    value = 4

    def __init__(self) -> None:
        pass


def test_starting_value_of_a_base_field() -> None:
    assert Restart().count == 2
    assert Start().count == 1
    assert TypedInt().value == 4


@value_type
@dataclass
class Point:
    x: int
    y: int = 2


def seven() -> int:
    return 7


class Makes:
    @staticmethod
    def point() -> Point:
        return Point(8)


class Constants:
    made: Final[Point] = Makes.point()
    minus: Final[int] = -1
    plus: Final[int] = +1
    inverted: Final[int] = ~1
    real: Final[float] = 1.5
    point: Final[Point] = Point(1, 3)
    negative: Final[Point] = Point(-1)
    by_name: Final[Point] = Point(x=5)
    summed: Final[int] = 2 + 3
    summed_point: Final[Point] = Point(1 + 1)
    unpacked: Final[Point] = Point(*(1, 2))
    called: Final[int] = seven()
    from_module: Final[int] = int("3")
    inferred: Final = 5
    inferred_list: Final = [1]


@dataclass
class ConstantsData:
    a: Final[int] = 3
    b: Final[int] = field(default=4)
    c: Final[list[int]] = field(default_factory=list)


def test_final_fields() -> None:
    assert Constants.minus == -1 and Constants.plus == 1 and Constants.real == 1.5
    assert Constants.point.y == 3 and Constants.negative.x == -1 and Constants.inferred == 5
    c = Constants()
    assert c.inverted == -2 and c.by_name.x == 5 and c.summed == 5 and c.summed_point.x == 2
    assert c.made.x == 8 and c.unpacked.y == 2 and c.called == 7 and c.from_module == 3 and c.inferred_list == [1]
    d = ConstantsData(5)
    assert d.a == 5 and d.b == 4 and d.c == []


@dataclass(frozen=True)
class Hashed:
    x: int = field(hash=True, compare=False)
    y: int = field(hash=False)


@value_type
@dataclass
class OneItem:
    t: tuple[int]


@value_type
@dataclass
class OnePair:
    t: tuple[tuple[int, int]]


@value_type
@dataclass
class NoItem(object):
    t: tuple[()]
    n: int


@value_type
@dataclass
class Tree:
    children: list[Tree]
    n: int


def test_value_shapes() -> None:
    assert hash(Hashed(1, 2)) == hash(Hashed(1, 3))
    assert hash(Hashed(1, 2)) != hash(Hashed(2, 2))
    assert [OneItem((1,))][0].t[0] == 1
    assert [OnePair(((1, 2),))][0].t[0][1] == 2
    assert [NoItem((), 4)][0].n == 4
    assert Tree([Tree([], 1)], 2).children[0].n == 1


class ByShape[T]:
    @abstractmethod
    def plain(self, a: T) -> int: ...

    @abstractmethod
    def optional(self, a: T | None) -> int: ...

    @abstractmethod
    def positional(self, a: T, /) -> int: ...


class ByPoint(ByShape[Point]):
    def plain(self, a: Point) -> int:
        return a.x

    def optional(self, a: Point | None) -> int:
        return 0 if a is None else a.x

    def positional(self, a: Point) -> int:
        return a.y


class ByPair(ByShape[tuple[int, int]]):
    def plain(self, a: tuple[int, int]) -> int:
        return a[0]

    def optional(self, a: tuple[int, int] | None) -> int:
        return 0 if a is None else a[0]

    def positional(self, a: tuple[int, int], /) -> int:
        return a[1]


class TakesPoint:
    def exact(self, a: Point) -> int:
        return 1

    def pair(self, a: tuple[int, int]) -> int:
        return 1


class TakesMore(TakesPoint):
    def exact(self, a: Point | None) -> int:
        return 2

    def pair(self, a: tuple[object, int]) -> int:
        return a[1]


def test_aggregate_arguments_through_the_base() -> None:
    p: ByShape[Point] = ByPoint()
    assert p.plain(Point(1)) == 1 and p.optional(None) == 0 and p.optional(Point(2)) == 2
    assert p.positional(Point(1, 9)) == 9
    q: ByShape[tuple[int, int]] = ByPair()
    assert q.plain((1, 2)) == 1 and q.optional((3, 4)) == 3 and q.positional((5, 6)) == 6
    t: TakesPoint = TakesMore()
    assert t.exact(Point(1)) == 2 and t.pair((1, 8)) == 8


class Open:
    def __iter__(self, *args: int, **kwargs: int) -> Iterator[int]:
        yield len(args) + len(kwargs)


class BoolSource(Source[bool]):
    def get(self) -> bool:
        return True


def flags() -> Iterator[bool]:
    yield True
    yield False


def pairs() -> Iterator[tuple[int, int]]:
    yield (1, 2)


def products(items: Iterator[tuple[int, int]]) -> int:
    n = 0
    for a, b in items:
        n += a * b
    return n


class Sums:
    total: int = 0

    @property
    def items(self) -> Iterator[tuple[int, int]]:
        return pairs()

    @items.setter
    def items(self, items: Iterator[tuple[int, int]]) -> None:
        self.total += products(items)


def test_elements_of_iteration() -> None:
    sums = Sums()
    sums.items = pairs()
    assert sums.total == 2
    assert [n for n in Open()] == [0]
    s: Source[bool] = BoolSource()
    assert s.get() and [f for f in flags()] == [True, False]
    assert products(pairs()) == 2


@runtime_checkable
class Gets[T](Protocol):
    def get(self) -> T: ...


class IntGets(Gets[int]):
    def get(self) -> int:
        return 4


class Speaks(typing.Protocol):
    def speak(self) -> None: ...


class Speaker(Speaks):
    def speak(self) -> None:
        LOG.append("spoke")


def test_derived_protocols() -> None:
    g: Gets[int] = IntGets()
    assert g.get() == 4
    LOG.clear()
    s: Speaks = Speaker()
    s.speak()
    assert LOG == ["spoke"]


class Numbers(Iterable[int]):
    def __iter__(self) -> Iterator[int]:
        yield 5


class Collects:
    def all(self) -> Iterable[int]:
        return [1]


class CollectsNumbers(Collects):
    def all(self) -> Numbers:
        return Numbers()


class Pen[T]:
    def animals(self) -> Iterable[Animal]:
        return [Animal()]

    def anything(self) -> object:
        return "pen"


class CatPen[T](Pen[T]):
    def animals(self) -> Iterable[Cat]:
        return [Cat()]

    def anything(self) -> Iterator[int]:
        yield 2


def test_returns_of_another_instantiation() -> None:
    c: Collects = CollectsNumbers()
    assert list(c.all()) == [5]
    p: Pen[int] = CatPen[int]()
    assert [a.name() for a in p.animals()] == ["cat"]
    assert not isinstance(p.anything(), str)


class OneByPosition(ABC):
    def e(self, a: int, /) -> int:
        return 1


class OneByName(ABC):
    def e(self, a: int) -> int:
        return 2


class ByNameFirst(OneByName, OneByPosition):
    pass


class Fault(ValueError, Named, Labelled):
    pass


class OtherStart(Start):
    count: int = 7


class StartedElsewhere(OtherStart, Other):
    pass


def test_bases_in_other_shapes() -> None:
    p: OneByPosition = ByNameFirst()
    assert p.e(1) == 2
    n: Labelled = Fault("x")
    assert n.label() == "named"
    assert StartedElsewhere().count == 7


class Shows:
    def show(self, x: int):
        LOG.append(str(x))


class Noted(Enum):
    X = 1
    note: int


class HidesAbstract:
    @abstractmethod
    def __hidden(self) -> int: ...

    @staticmethod
    def shown() -> int:
        return 1


def of_type[T](kind: type[T], value: T) -> T:
    return value


def class_name[T](kind: type[T]) -> str:
    return kind.__name__


def test_undeclared_and_unassigned() -> None:
    assert class_name(Point) == "Point" and class_name(Cat) == "Cat"
    LOG.clear()
    Shows().show(3)
    assert LOG == ["3"]
    assert Noted.X.value == 1
    assert HidesAbstract.shown() == 1
    assert of_type(Point, Point(1)).x == 1 and of_type(Cat, Cat()).name() == "cat"


class Quiet:
    @__noexcept__
    def level(self) -> int:
        return 1

    @__noexcept__(False)
    def loud(self) -> int:
        return 5


class Quieter(Quiet):
    def level(self) -> int:
        return 2


class Quietest(Quieter):
    def level(self) -> int:
        return 3


def levels(q: Quieter) -> int:
    return q.level() + q.loud()


def test_noexcept_through_two_overrides() -> None:
    assert levels(Quietest()) == 8


class Measured(ABC):
    @property
    def width(self) -> int:
        return 1

    @property
    def height(self) -> int:
        return 5


class Counted(ABC):
    def count(self) -> int:
        return 4


class Reaches(Counted, Measured, object):
    @property
    def height(self) -> int:
        return super().height + 1

    def count(self) -> int:
        return super().count() + 1


class Loud(ValueError):
    def __init__(self, text: str) -> None:
        super().__init__(text + "!")


class LoudNamed(Loud, Named):
    pass


def test_super_past_the_first_base() -> None:
    assert Reaches().height == 6 and Reaches().count() == 5
    e = LoudNamed("a")
    assert str(e) == "a!" and e.label() == "named"


class OfAnyType[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


def class_of(c: type[Cat], d: type[Cat] | None, e: type) -> str:
    return f"{type(c).__name__} {type(d).__name__} {type(e).__name__} {type(type(c)) is type(c)}"


def test_class_of_a_class() -> None:
    assert class_of(Cat, Cat, Cat) == "type type type True"
    assert class_of(Cat, None, int) == "type NoneType type True"
    assert type(OfAnyType).__name__ == "type" and type(OfAnyType) is type(int)
    assert not (OfAnyType is None) and OfAnyType is not None and None != OfAnyType
    assert type(Cat()).__name__ == "Cat" and type(OfAnyType(1).v) is int


class Factory:
    @staticmethod
    def successor(n: int) -> int:
        return n + 1

    @classmethod
    def count(cls, *more: int, by: int = 1) -> int:
        return by + len(more)


class Counting(Factory):
    def through_super(self) -> int:
        return super().successor(1) * 100 + super().count(1, 2, by=3)

    @staticmethod
    def successor(n: int) -> int:
        return -n

    @classmethod
    def count(cls, *more: int, by: int = 1) -> int:
        return 10 * super().count(by=by)


def test_super_of_static_and_class_methods() -> None:
    assert Counting().through_super() == 205
    assert Counting.count(by=4) == 40


class Limits:
    LIMIT: Final = 5
    NAMES: Final[tuple[str, str]] = ("a", "b")


class Tighter(Limits):
    def shown(self) -> int:
        return Tighter.LIMIT + self.LIMIT


class Own(Tighter):
    LIMIT: int = 7


class BelowOwn(Own):
    pass


def default_limit(n: int = Tighter.LIMIT) -> int:
    return n


def test_inherited_constants() -> None:
    assert Tighter.LIMIT == 5 and Tighter.NAMES[1] == "b" and Tighter().shown() == 10
    assert Own.LIMIT == 7 and BelowOwn.LIMIT == 7 and default_limit() == 5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_narrowed_returns_through_the_base, test_narrowed_returns_through_the_base.__name__)
    registry.add_test_method(test_wider_parameters, test_wider_parameters.__name__)
    registry.add_test_method(test_iteration, test_iteration.__name__)
    registry.add_test_method(test_alias_of_never, test_alias_of_never.__name__)
    registry.add_test_method(test_runtime_protocol_of_a_generator, test_runtime_protocol_of_a_generator.__name__)
    registry.add_test_method(test_members_of_two_bases, test_members_of_two_bases.__name__)
    registry.add_test_method(test_starting_value_of_a_base_field, test_starting_value_of_a_base_field.__name__)
    registry.add_test_method(test_final_fields, test_final_fields.__name__)
    registry.add_test_method(test_value_shapes, test_value_shapes.__name__)
    registry.add_test_method(test_aggregate_arguments_through_the_base, test_aggregate_arguments_through_the_base.__name__)
    registry.add_test_method(test_elements_of_iteration, test_elements_of_iteration.__name__)
    registry.add_test_method(test_derived_protocols, test_derived_protocols.__name__)
    registry.add_test_method(test_returns_of_another_instantiation, test_returns_of_another_instantiation.__name__)
    registry.add_test_method(test_bases_in_other_shapes, test_bases_in_other_shapes.__name__)
    registry.add_test_method(test_undeclared_and_unassigned, test_undeclared_and_unassigned.__name__)
    registry.add_test_method(test_noexcept_through_two_overrides, test_noexcept_through_two_overrides.__name__)
    registry.add_test_method(test_super_past_the_first_base, test_super_past_the_first_base.__name__)
    registry.add_test_method(test_class_of_a_class, test_class_of_a_class.__name__)
    registry.add_test_method(test_super_of_static_and_class_methods, test_super_of_static_and_class_methods.__name__)
    registry.add_test_method(test_inherited_constants, test_inherited_constants.__name__)
