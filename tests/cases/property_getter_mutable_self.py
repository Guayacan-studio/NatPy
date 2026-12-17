# natpy-test: kind=case expect=run
# summary: a @property getter is an ordinary method: it may call other (overridable) methods on
#   `self` and lazily cache into its own fields -- across inheritance, an abstract getter slot, a
#   generic class, the class-level descriptor (`fget`/`__get__`), and a caught exception (`except E
#   as e`: getter, method call, field write and setter on `e`)
# exercises: classes-inheritance.md §7, exceptions.md §5
from __future__ import annotations
from abc import ABC, abstractmethod
from test_registry import ITestRegistry
from typing import cast


# ---- getter calling an ordinary method on self, lazy caching ----


class Node:
    _x: int
    _cache: int
    _dirty: bool
    computed: int

    def __init__(self, x: int) -> None:
        self._x = x
        self._cache = 0
        self._dirty = True
        self.computed = 0

    def _make(self, offset: int) -> int:
        self.computed += 1
        return self._x + offset

    @property
    def plain(self) -> int:
        return self._make(1)

    @property
    def cached(self) -> int:
        if self._dirty:
            self._cache = self._make(10)
            self._dirty = False
        return self._cache

    @property
    def x(self) -> int:
        return self._x

    @x.setter
    def x(self, value: int) -> None:
        self._x = value
        self._dirty = True

    @property
    def chained(self) -> int:
        # A getter reading other (non-const) getters.
        return self.cached + self.plain


def test_getter_calls_method_and_caches() -> None:
    n = Node(5)
    assert n.plain == 6
    assert n.computed == 1
    assert n.cached == 15
    assert n.cached == 15
    assert n.computed == 2
    n.x = 7
    assert n.cached == 17
    assert n.computed == 3
    assert n.chained == 17 + 8
    assert n.computed == 4


# ---- a getter dispatching to a subclass override of the method it calls ----


class Shape:
    _hits: int

    def __init__(self) -> None:
        self._hits = 0

    def _make_box(self, scale: int) -> int:
        return 0

    @property
    def box(self) -> int:
        self._hits += 1
        return self._make_box(2)

    @property
    def hits(self) -> int:
        return self._hits


class Square(Shape):
    side: int

    def __init__(self, side: int) -> None:
        super().__init__()
        self.side = side

    def _make_box(self, scale: int) -> int:
        return self.side * scale


class BigSquare(Square):
    @property
    def box(self) -> int:
        return super().box * 10


def test_getter_virtual_dispatch() -> None:
    shapes: list[Shape] = [Shape(), Square(3), BigSquare(4)]
    boxes: list[int] = []
    for s in shapes:
        boxes.append(s.box)
    assert boxes == [0, 6, 80]
    for s in shapes:
        assert s.hits == 1


# ---- an abstract getter implemented by a caching getter ----


class Sized(ABC):
    @property
    @abstractmethod
    def size(self) -> int: ...

    def doubled(self) -> int:
        return self.size * 2


class LazySized(Sized):
    _size: int
    _loads: int

    def __init__(self) -> None:
        self._size = -1
        self._loads = 0

    def _load(self) -> int:
        self._loads += 1
        return 21

    @property
    def size(self) -> int:
        if self._size < 0:
            self._size = self._load()
        return self._size

    @property
    def loads(self) -> int:
        return self._loads


def test_abstract_getter_slot() -> None:
    lazy = LazySized()
    s: Sized = lazy
    assert s.size == 21
    assert s.doubled() == 42
    assert lazy.loads == 1


# ---- a generic class with a caching getter ----


class Memo[T]:
    _source: list[T]
    _first: T | None
    reads: int

    def __init__(self, source: list[T]) -> None:
        self._source = source
        self._first = None
        self.reads = 0

    def _compute(self) -> T:
        self.reads += 1
        return self._source[0]

    @property
    def first(self) -> T:
        cached = self._first
        if cached is not None:
            return cached
        value = self._compute()
        self._first = value
        return value


def test_generic_caching_getter() -> None:
    m = Memo[str](["a", "b"])
    assert m.first == "a"
    assert m.first == "a"
    assert m.reads == 1
    ints = Memo[int]([7])
    assert ints.first == 7
    assert ints.first == 7
    assert ints.reads == 1


# ---- the class-level descriptor dispatches to the mutating getter ----


def test_descriptor_calls_mutating_getter() -> None:
    n = Node(1)
    assert type(n).cached.fget(n) == 11
    assert cast(int, Node.cached.__get__(n)) == 11
    assert n.computed == 1
    assert cast(int, Node.plain.__get__(n)) == 2
    assert n.computed == 2


# ---- a caught exception is a mutable object ----


class RetryError(Exception):
    attempts: int
    _label: str
    _label_reads: int

    def __init__(self, attempts: int) -> None:
        super().__init__("retry")
        self.attempts = attempts
        self._label = ""
        self._label_reads = 0

    def bump(self) -> int:
        self.attempts += 1
        return self.attempts

    @property
    def label(self) -> str:
        if self._label == "":
            self._label_reads += 1
            self._label = "attempts=" + str(self.attempts)
        return self._label

    @property
    def label_reads(self) -> int:
        return self._label_reads

    @property
    def limit(self) -> int:
        return self.attempts * 10

    @limit.setter
    def limit(self, value: int) -> None:
        self.attempts = value // 10


def test_caught_exception_is_mutable() -> None:
    seen: list[str] = []
    try:
        raise RetryError(2)
    except RetryError as e:
        seen.append(e.label)
        seen.append(e.label)
        seen.append(str(e.label_reads))
        seen.append(str(e.bump()))
        e.attempts = e.attempts + 1
        seen.append(str(e.attempts))
        e.limit = 70
        seen.append(str(e.attempts))
        seen.append(str(e.limit))
    assert seen == ["attempts=2", "attempts=2", "1", "3", "4", "7", "70"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_getter_calls_method_and_caches, test_getter_calls_method_and_caches.__name__)
    registry.add_test_method(test_getter_virtual_dispatch, test_getter_virtual_dispatch.__name__)
    registry.add_test_method(test_abstract_getter_slot, test_abstract_getter_slot.__name__)
    registry.add_test_method(test_generic_caching_getter, test_generic_caching_getter.__name__)
    registry.add_test_method(test_descriptor_calls_mutating_getter, test_descriptor_calls_mutating_getter.__name__)
    registry.add_test_method(test_caught_exception_is_mutable, test_caught_exception_is_mutable.__name__)
