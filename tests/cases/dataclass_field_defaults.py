# natpy-test: kind=case expect=run
# summary: omitted defaulted parameters before a later keyword argument --
#   dataclass constructors (reference, @value_type, generic, inherited, and a
#   plain subclass inheriting the dataclass __init__), __init__, functions and
#   methods -- take their real default, whatever its shape (scalar, str, None,
#   enum member, tuple, constructor or function call); `field(default=...)` is
#   evaluated once and shared like CPython's class-creation-time default, while
#   `field(default_factory=...)` (class, function or lambda) runs per instance
# exercises: 01-type-system/dataclasses.md §6,
#   03-semantics/functions-and-calls.md's argument-binding section

from __future__ import annotations
from test_registry import ITestRegistry
from dataclasses import dataclass, field
from enum import Enum
from collections.abc import Callable
from typing import Final, Sequence
from natpy import value_type


LIMIT: Final[int] = 40

_counter: list[int] = [0]


def next_id() -> int:
    _counter[0] += 1
    return _counter[0]


def seven() -> int:
    return 7


class Mode(Enum):
    FAST = 1
    SLOW = 2


class Tracker:
    hits: int

    def __init__(self, hits: int = 0) -> None:
        self.hits = hits


def make_tracker() -> Tracker:
    return Tracker(100)


@dataclass(frozen=True)
class Event:
    tag: int
    new_items: Sequence[int] = ()
    new_indices: Sequence[int] = ()
    old_items: Sequence[int] = ()
    old_indices: Sequence[int] = ()


@dataclass
class Settings:
    name: str
    scale: float = 1.5
    title: str = "untitled"
    mode: Mode = Mode.SLOW
    parent: Settings | None = None
    limit: int = LIMIT
    base: int = seven()
    tracker: Tracker = Tracker(5)
    made: Tracker = make_tracker()
    last: bool = False


@dataclass
class Bag:
    label: str = "bag"
    items: list[int] = field(default_factory=list)
    index: dict[str, int] = field(default_factory=dict)
    ident: int = field(default_factory=next_id)
    tracker: Tracker = field(default_factory=Tracker)
    doubled: list[int] = field(default_factory=lambda: [1, 2])
    shared: Tracker = field(default=Tracker(9))
    size: int = field(default=3)


@dataclass(frozen=True)
@value_type
class Ticks:
    count: int

    @classmethod
    def of(cls, tens: int = 0, ones: int = 0) -> Ticks:
        return Ticks(tens * 10 + ones)


@dataclass
class Clock:
    start: Ticks = Ticks.of(ones=3)
    tracker: Tracker = Tracker(hits=8)
    step: int = 1


@dataclass(frozen=True)
@value_type
class Span:
    start: int = 0
    length: int = 1
    step: int = 1


@dataclass(frozen=True)
class Tagged[T]:
    value: T
    note: str = "n"
    weight: int = 2
    extra: Sequence[T] = ()


@dataclass
class Base:
    a: int = 1
    b: str = "b"


@dataclass
class Derived(Base):
    c: int = 3
    d: float = 4.5


class Plain(Derived):
    def total(self) -> float:
        return self.a + self.c + self.d


class Widget:
    width: int
    height: int
    border: int
    tracker: Tracker

    def __init__(self, width: int = 10, height: int = seven(), border: int = LIMIT,
                 tracker: Tracker = Tracker(1)) -> None:
        self.width = width
        self.height = height
        self.border = border
        self.tracker = tracker

    def area(self, scale: int = 1, extra: int = seven(), bonus: int = 0) -> int:
        return self.width * self.height * scale + extra + bonus

    @staticmethod
    def make(width: int = 2, height: int = seven(), label: str = "w") -> str:
        return label + str(width * height)


def combine(a: int = 1, b: int = seven(), c: str = "c", d: Mode = Mode.FAST, e: int = LIMIT) -> str:
    return str(a) + ":" + str(b) + ":" + c + ":" + d.name + ":" + str(e)


def measure(start: Ticks = Ticks.of(tens=2), tracker: Tracker = Tracker(hits=3), bonus: int = 0) -> int:
    return start.count + tracker.hits + bonus


def literals(nums: list[int] = [1, 2, 3], names: dict[str, int] = {"a": 1, "b": 2},
             words: Sequence[str] = ("x", "y"), tags: set[str] = {"t"}, last: int = 0) -> str:
    nums.append(last)
    return str(len(nums)) + ":" + str(names["b"]) + ":" + words[1] + ":" + str("t" in tags)


@dataclass
class Table:
    rows: list[list[int]] = field(default_factory=lambda: [[1], [2, 3]])
    names: dict[str, str] = field(default_factory=lambda: {"k": "v"})
    title: str = "t"


def test_skipped_middle_sequence_defaults() -> None:
    ev = Event(tag=1, old_items=[7])
    assert len(ev.new_items) == 0
    assert len(ev.new_indices) == 0
    assert list(ev.old_items) == [7]
    assert len(ev.old_indices) == 0
    ev2 = Event(2, new_indices=[1, 2], old_indices=[3])
    assert list(ev2.new_indices) == [1, 2]
    assert list(ev2.old_indices) == [3]
    assert len(ev2.old_items) == 0


def test_every_default_shape() -> None:
    s = Settings("s", last=True)
    assert s.scale == 1.5
    assert s.title == "untitled"
    assert s.mode == Mode.SLOW
    assert s.parent is None
    assert s.limit == 40
    assert s.base == 7
    assert s.tracker.hits == 5
    assert s.made.hits == 100
    assert s.last
    t = Settings(name="t", parent=s, made=Tracker(1))
    assert t.parent is s
    assert t.made.hits == 1
    assert t.title == "untitled"
    # A non-literal default is evaluated once, as in CPython: every instance shares it.
    assert s.tracker is t.tracker
    u = Settings(name="u")
    assert u.made is s.made


def test_field_default_factory() -> None:
    a = Bag(size=5)
    b = Bag(label="b")
    a.items.append(1)
    a.index["k"] = 1
    assert len(b.items) == 0
    assert len(b.index) == 0
    assert a.items is not b.items
    assert a.ident != b.ident
    assert a.tracker is not b.tracker
    assert a.doubled == [1, 2]
    assert a.doubled is not b.doubled
    assert a.shared is b.shared
    assert a.shared.hits == 9
    assert a.size == 5
    assert b.size == 3
    c = Bag("c", [4], ident=99)
    assert c.items == [4]
    assert c.ident == 99


def test_keyword_argument_defaults() -> None:
    c = Clock(step=4)
    assert c.start.count == 3
    assert c.tracker.hits == 8
    assert c.step == 4
    assert Clock(Ticks.of(tens=1)).start.count == 10
    assert measure(bonus=2) == 25


def test_value_type_and_generic() -> None:
    sp = Span(step=3)
    assert sp.start == 0
    assert sp.length == 1
    assert sp.step == 3
    tg = Tagged[int](5, weight=9)
    assert tg.value == 5
    assert tg.note == "n"
    assert tg.weight == 9
    assert len(tg.extra) == 0
    ts = Tagged[str]("x", extra=["y"])
    assert ts.weight == 2
    assert list(ts.extra) == ["y"]


def test_inherited_fields() -> None:
    d = Derived(d=1.0)
    assert d.a == 1
    assert d.b == "b"
    assert d.c == 3
    assert d.d == 1.0
    e = Derived(5, c=6)
    assert e.a == 5
    assert e.b == "b"
    assert e.c == 6
    p = Plain(b="z", d=0.5)
    assert p.a == 1
    assert p.b == "z"
    assert p.c == 3
    assert p.total() == 4.5
    assert Plain(2, "y", 4, 1.0).total() == 7.0


def test_init_function_and_method_defaults() -> None:
    w = Widget(border=2)
    assert w.width == 10
    assert w.height == 7
    assert w.border == 2
    assert w.tracker.hits == 1
    w2 = Widget(tracker=Tracker(3))
    assert w2.border == 40
    assert w2.height == 7
    assert Widget(height=1).tracker is Widget(height=2).tracker
    assert w.area(bonus=1) == 78
    assert w.area(scale=2, bonus=1) == 148
    assert Widget.make(label="m") == "m14"
    assert Widget.make(3, label="q") == "q21"
    assert combine(e=1) == "1:7:c:FAST:1"
    assert combine(2, d=Mode.SLOW) == "2:7:c:SLOW:40"
    assert combine(c="z") == "1:7:z:FAST:40"
    # A mutable default is one object shared by every call that omits it, as in CPython.
    assert literals(last=5) == "4:2:y:True"
    assert literals(last=6) == "5:2:y:True"
    assert literals([0], last=1) == "2:2:y:True"
    t1 = Table(title="a")
    t2 = Table()
    t1.rows[1].append(4)
    assert t1.rows == [[1], [2, 3, 4]]
    assert t2.rows == [[1], [2, 3]]
    assert t2.names["k"] == "v"


def three() -> int:
    return 3


class Factory:
    @staticmethod
    def make() -> list[int]:
        return [1, 2]


chosen: Callable[[], int] = three


@dataclass
class ByName:
    a: int = field(default_factory=chosen)
    b: list[int] = field(default_factory=Factory.make)
    c: float = field(default_factory=float)
    d: tuple[int, ...] = field(default_factory=tuple)
    e: object = field(default_factory=Factory)
    f: int | None = field(default_factory=three)
    g: Sequence[int] = field(default_factory=list)


def test_factories_given_by_name() -> None:
    v = ByName()
    assert (v.a, v.b, v.c, v.d, v.f, list(v.g)) == (3, [1, 2], 0.0, (), 3, [])
    assert isinstance(v.e, Factory)
    v.b.append(3)
    assert ByName(a=5).b == [1, 2]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_skipped_middle_sequence_defaults, test_skipped_middle_sequence_defaults.__name__)
    registry.add_test_method(test_every_default_shape, test_every_default_shape.__name__)
    registry.add_test_method(test_field_default_factory, test_field_default_factory.__name__)
    registry.add_test_method(test_keyword_argument_defaults, test_keyword_argument_defaults.__name__)
    registry.add_test_method(test_value_type_and_generic, test_value_type_and_generic.__name__)
    registry.add_test_method(test_inherited_fields, test_inherited_fields.__name__)
    registry.add_test_method(test_init_function_and_method_defaults, test_init_function_and_method_defaults.__name__)
    registry.add_test_method(test_factories_given_by_name, test_factories_given_by_name.__name__)
