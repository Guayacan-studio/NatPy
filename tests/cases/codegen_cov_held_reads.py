# natpy-test: kind=case expect=run
# summary: a value read from a field or a module variable stays alive while the rest of its expression runs, whatever
#   replaces it meanwhile: a closure that shares its name with another, a method reached through a base's `self`, a
#   `__len__`, a type parameter's method, a callable in a nullable global; and classes named like the builtins
# exercises: 04-compiler-internals/store-effects.md
from __future__ import annotations

import collections
import stat
import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Protocol, final

from test_registry import ITestRegistry


@final
class Node:
    tag: str
    next: Node | None

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.next = None

    def show(self, k: int) -> str:
        return self.tag + str(k)


@final
class Holder:
    cur: Node
    maybe: Node | None
    kids: collections.OrderedDict[str, int]

    def __init__(self) -> None:
        self.cur = Node("first")
        self.maybe = None
        self.kids = collections.OrderedDict()
        self.kids["a"] = 1

    def swap(self) -> int:
        self.cur = Node("swapped")
        return 7


# The inner `store` replaces `h.cur`; the outer one, of the same name, stores nothing.
def closures_of_one_name(h: Holder) -> str:
    def replace() -> int:
        def store(k: int) -> int:
            h.cur = Node("second")
            return k
        return store(1)

    def store(k: int) -> int:
        return k

    return h.cur.show(replace()) + str(store(2))


def closure_reads_captured(h: Holder) -> str:
    n = 3

    def read() -> int:
        return n

    return h.cur.show(read())


class Runner:
    @final
    def run(self) -> int:
        return self.step()

    def step(self) -> int:
        return 1


@final
class Swapper(Runner):
    h: Holder

    def __init__(self, h: Holder) -> None:
        self.h = h

    def step(self) -> int:
        self.h.cur = Node("stepped")
        return 2


@final
class Fields(Runner):
    names: list[str]
    count: int

    def __init__(self) -> None:
        self.names = []
        self.count = 0


def through_base_self(h: Holder, r: Swapper, f: Fields) -> str:
    return h.cur.show(f.run()) + h.cur.show(r.run())


# A constructor that calls an overridable method of its own object.
class Set0:
    ready: int

    def __init__(self) -> None:
        self.ready = 0
        self.prepare()

    def prepare(self) -> None:
        self.ready = 1


@final
class Set1(Set0):
    def prepare(self) -> None:
        _host.cur = Node("prepared")
        self.ready = 2


_host: Holder = Holder()


def constructor_calls_override() -> str:
    return _host.cur.show(Set1().ready) + _host.cur.tag


@final
class Lengthy:
    def __len__(self) -> int:
        _host.cur = Node("measured")
        return 4


def through_len(x: Lengthy) -> str:
    return _host.cur.show(len(x)) + _host.cur.tag


class Slot[T]:
    last: T

    def __init__(self, x: T) -> None:
        self.last = x

    @final
    def put(self, x: T) -> T:
        old = self.last
        self.last = x
        return old

    def twice(self, x: T) -> T:
        self.put(x)
        return self.put(x)


def same[T](x: T) -> T:
    return x


def first[S: Sequence[int]](xs: S) -> int:
    return xs[0]


class Button:
    on: Callable[[int], int]

    def __init__(self) -> None:
        self.on = lambda x: x + 1


_button: Button | None = None


def drop_button(k: int) -> int:
    global _button
    _button = None
    return k


def click() -> int:
    if _button is not None:
        return _button.on(drop_button(3))
    return 0


class Shape:
    side: int

    def __init__(self) -> None:
        self.side = 1


class Square(Shape):
    def area(self, k: int) -> int:
        return self.side * k


@final
class Scene:
    shape: Shape | None

    def __init__(self) -> None:
        self.shape = Square()

    def clear(self) -> int:
        self.shape = None
        return 5

    def measure(self) -> int:
        if isinstance(self.shape, Square):
            return self.shape.area(self.clear())
        return -1


# Reads through a chain while a lock is held: another thread may store in between.
def under_lock(h: Holder, lock: threading.Lock) -> str:
    cur = h.cur
    out = cur.tag
    with lock:
        out += cur.tag
    out += cur.tag
    return out


def walk(h: Holder) -> str:
    out = ""
    a = Node("a")
    a.next = Node("b")
    h.maybe = a
    n: Node | None = h.maybe
    while n is not None:
        out += n.tag
        n = n.next
    return out


@final
class Err(ValueError):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__("err")
        self.code = code


@final
class Keeper:
    err: Err
    h: Holder

    def __init__(self, h: Holder) -> None:
        self.err = Err(1)
        self.h = h

    def fail(self) -> int:
        self.err = Err(2)
        return self.err.code


def releases_an_exception(h: Holder, k: Keeper) -> str:
    return h.cur.show(k.fail())


@final
@dataclass
class Pair(Runner):
    a: int = 1
    b: list[int] | None = None


def builds_a_dataclass(h: Holder) -> str:
    return h.cur.show(Pair().a + Pair(2, [3]).a)


class Named(Protocol):
    def name(self) -> str: ...


@final
class Dog(Named):
    def name(self) -> str:
        return "dog"


def protocol_truth(d: Dog | None, h: Holder) -> str:
    return h.cur.show(1 if d else 2)


def count_up(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def through_generator(h: Holder, it: Iterator[int]) -> str:
    return h.cur.show(sum(it))


def function_truth(h: Holder) -> str:
    return h.cur.show(0 if not count_up else 1)


# Classes of the program that share a name with a builtin.
class Counter:
    n: int

    def __init__(self) -> None:
        self.n = 0

    def __bool__(self) -> bool:
        self.n += 1
        return self.n > 1


def own_builtins(h: Holder) -> str:
    c = Counter()
    return h.cur.show(1 if c else 0) + h.cur.show(1 if c else 0) + str(bool(c))


def ordered_reads(h: Holder) -> str:
    return h.cur.show(h.kids["a"]) + h.cur.show(1 if "a" in h.kids else 0)


# A cursor through a list of links, bound again to where it started.
class Link:
    next: Link
    v: int

    def __init__(self, v: int) -> None:
        self.v = v
        self.next = self


class Ring:
    first: Link
    other: Link

    def __init__(self) -> None:
        self.first = Link(1)
        self.first.next = Link(2)
        self.other = Link(9)


def hops(r: Ring, k: int) -> int:
    c = r.first
    total = 0
    for _ in range(k):
        total += c.v
        c = c.next
    c = r.first
    return total + c.v


def two_cursors(r: Ring, first: bool) -> int:
    total = 0
    if first:
        c = r.first
        total += c.v
    else:
        c = r.other
        total += c.v * 10
    return total + c.v


@final
class Mixed:
    value: object | None
    nothing: None

    def __init__(self) -> None:
        self.value = 4
        self.nothing = None

    def clear(self) -> int:
        self.value = None
        return 5

    def read(self) -> int:
        if isinstance(self.value, int):
            return add(self.value, self.clear())
        return -1


def add(a: int, b: int) -> int:
    return a + b


def tagged[T](o: object, x: T) -> T:
    return x if o is None else x


def generic_call(h: Holder, o: object) -> str:
    return h.cur.show(tagged(o, 3))


@final
class GenericRunner[T](Runner):
    last: T

    def __init__(self, last: T) -> None:
        self.last = last


@final
class Maybe[T]:
    v: T | None

    def __init__(self, v: T) -> None:
        self.v = v

    def clear(self) -> int:
        self.v = None
        return 1

    def take(self) -> str:
        if self.v is not None:
            return str(same(self.v)) + str(self.clear())
        return "none"


# A function of the stdlib may order this thread with another one, which may store the field meanwhile.
def across_a_stdlib_call(h: Holder) -> str:
    cur = h.cur
    out = cur.tag
    folder = stat.S_ISDIR(0)
    return out + cur.tag + str(folder)



def make_one() -> int:
    _host.cur = Node("made")
    return 1


@final
@dataclass
class Made:
    plain: int = -3
    listed: list[int] = field(default_factory=list)
    called: int = field(default_factory=make_one)


@final
@dataclass
class MadeInline:
    called: int = field(default_factory=lambda: make_one() + 1)


def factories() -> str:
    _host.cur = Node("old")
    first = _host.cur.show(Made().called)
    _host.cur = Node("older")
    return first + _host.cur.show(MadeInline().called) + _host.cur.tag


def error_truth(k: Keeper, h: Holder) -> str:
    return h.cur.show(1 if k.err else 0)


def same_callable(a: Callable[[int], int] | None, b: Callable[[int], int] | None) -> bool:
    return a is b and a == b and not a is not b and not a != b


def is_twice(f: Callable[[int], int]) -> bool:
    return f is twice


def twice(x: int) -> int:
    return x * 2


def thrice(x: int) -> int:
    return x * 3


def text_of() -> str:
    return "text"


def test_identity() -> None:
    assert twice is twice and twice is not thrice and twice == twice and twice != thrice
    assert twice is not text_of and twice != text_of
    assert is_twice(twice) and not is_twice(thrice)
    assert same_callable(twice, twice) and same_callable(None, None)
    assert not same_callable(twice, None) and not same_callable(twice, thrice)
    g = count_up(1)
    assert g and bool(g)


def test_closures() -> None:
    h = Holder()
    assert closures_of_one_name(h) == "first12" and h.cur.tag == "second"
    assert closure_reads_captured(h) == "second3"


def test_calls() -> None:
    h = Holder()
    assert through_base_self(h, Swapper(h), Fields()) == "first1first2" and h.cur.tag == "stepped"
    assert constructor_calls_override() == "first2prepared"
    assert through_len(Lengthy()) == "prepared4measured"
    assert click() == 0
    global _button
    _button = Button()
    assert click() == 4 and _button is None
    assert Scene().measure() == 5
    k = Keeper(h)
    assert releases_an_exception(h, k) == "stepped2" and builds_a_dataclass(h) == "stepped3"


def test_generics() -> None:
    assert Slot(1).twice(2) == 2 and Slot("a").twice("b") == "b"
    b = Button()
    assert same(b.on)(same(1)) == 2 and first([4, 5]) == 4


def test_reads() -> None:
    h = Holder()
    assert under_lock(h, threading.Lock()) == "firstfirstfirst" and walk(h) == "ab"
    assert protocol_truth(Dog(), h) == "first1" and protocol_truth(None, h) == "first2"
    assert through_generator(h, count_up(4)) == "first6" and function_truth(h) == "first1"
    assert own_builtins(h) == "first0first1True"
    assert hops(Ring(), 2) == 4 and two_cursors(Ring(), True) == 2 and two_cursors(Ring(), False) == 99
    m = Mixed()
    assert generic_call(h, m) == "first3" and m.read() == 9 and m.nothing is None
    assert factories() == "old1older2made" and error_truth(Keeper(h), h) == "first1"
    assert h.cur.show(GenericRunner("x").run()) == "first1" and Maybe(5).take() == "51"
    assert across_a_stdlib_call(h) == "firstfirstFalse"
    assert ordered_reads(h) == "first1first1"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_closures, test_closures.__name__)
    registry.add_test_method(test_calls, test_calls.__name__)
    registry.add_test_method(test_generics, test_generics.__name__)
    registry.add_test_method(test_identity, test_identity.__name__)
    registry.add_test_method(test_reads, test_reads.__name__)
