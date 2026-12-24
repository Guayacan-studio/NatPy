# natpy-test: kind=case expect=run
# summary: a local that only reads through an object a field holds borrows it (refcount-elision.md Phase 3i) while nothing
#   the statements up to its last use run can store that field. Every way the field may change instead -- a store, an
#   alias, a callee, a property, a `__del__`, a callback, another thread behind a lock -- keeps the object alive. So does
#   an expression that reads through a `T | None` field and may drop it (store-effects.md §3).
from __future__ import annotations
from collections.abc import Callable
from dataclasses import dataclass
from typing import final
from natpy import value_type
from test_registry import ITestRegistry
import threading


@final
class Part:
    tag: str
    gone: bool
    n: int
    inner: Part | None

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.gone = False
        self.n = 0
        self.inner = None

    def __del__(self) -> None:
        self.gone = True

    def use(self) -> int:
        assert not self.gone
        self.n += 1
        return self.n


@final
class Box:
    part: Part
    other: Part

    def __init__(self, tag: str) -> None:
        self.part = Part(tag)
        self.other = Part(tag + "'")

    def replace(self, tag: str) -> None:
        self.part = Part(tag)

    def replace_other(self, tag: str) -> None:
        self.other = Part(tag)

    # the borrowed shapes

    def reads(self) -> int:
        p = self.part
        p.n = 5
        q = self.other
        return p.use() + q.use() + p.n

    def stores_another_field(self) -> int:
        p = self.part
        self.other = Part("o2")
        return p.use()

    def lends(self) -> int:
        p = self.part
        return peek(p) + p.use()

    # the owning ones

    def stores_it(self) -> int:
        p = self.part
        self.part = Part("new")
        return p.use()

    def calls_a_store(self) -> int:
        p = self.part
        self.replace("new")
        return p.use()

    def stores_in_a_branch(self, flag: bool) -> int:
        p = self.part
        if flag:
            self.replace("new")
        return p.use()

    def stores_in_a_loop(self) -> int:
        total = 0
        for i in range(3):
            p = self.part
            total += p.use()
            self.replace("r" + str(i))
            total += p.use()
        return total

    def read_after_the_loop(self) -> int:
        p = self.part
        for i in range(2):
            self.replace("s" + str(i))
        return p.use()

    def returned(self) -> Part:
        p = self.part
        p.use()
        return p

    def runs(self, f: Callable[[], None]) -> int:
        p = self.part
        f()
        return p.use()

    def read_by_a_closure(self) -> int:
        p = self.part
        read = lambda: p.use()
        self.replace("new")
        return read()


def peek(p: Part) -> int:
    return len(p.tag)


def alias_stores_it(a: Box, b: Box) -> int:
    p = a.part
    b.part = Part("new")
    return p.use()


@final
class Room:
    box: Box

    def __init__(self, tag: str) -> None:
        self.box = Box(tag)

    def through_two(self) -> int:
        box = self.box
        part = box.part
        return part.use() + box.other.use()

    def outer_field_replaced(self) -> int:
        box = self.box
        part = box.part
        self.box = Box("new")
        return part.use()

    def in_one_chain(self) -> int:
        part = self.box.part
        self.box = Box("new")
        return part.use()


def root_bound_again(room: Room) -> int:
    box = room.box
    part = box.part
    room = Room("other")
    return part.use() + room.box.part.use()


def root_given_up() -> int:
    room = Room("g")
    box = room.box
    part = box.part
    n = swallow(room)
    return n + part.use()


def swallow(room: Room) -> int:
    n = room.box.part.use()
    room = Room("h")
    return n


# A destructor that replaces the field.
_shelf: list[Box] = []


@final
class Trigger:
    def __del__(self) -> None:
        for b in _shelf:
            b.replace("t")


def dropped_in_between(b: Box) -> int:
    t = Trigger()
    p = b.part
    t = Trigger()
    return p.use()


class Open:
    part: Part

    def __init__(self, tag: str) -> None:
        self.part = Part(tag)

    def hook(self) -> None:
        pass

    def calls_the_hook(self) -> int:
        p = self.part
        self.hook()
        return p.use()


class Overriding(Open):
    def hook(self) -> None:
        self.part = Part("new")


@final
class Reading:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@final
class Guarded:
    lock: threading.Lock
    last: Reading

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.last = Reading(0)

    def set(self, r: Reading) -> None:
        with self.lock:
            self.last = r

    # What is read under the lock stays the reader's after it.
    def read(self) -> int:
        with self.lock:
            r = self.last
        return r.n + r.n

    def read_locked(self) -> int:
        self.lock.acquire()
        r = self.last
        self.lock.release()
        return r.n + r.n


def write(g: Guarded, n: int) -> None:
    for i in range(n):
        g.set(Reading(i))


# ---- a `T | None` field read through its narrowing ----

@value_type
@dataclass(frozen=True)
class Spot:
    x: int
    part: Part


@final
class Limb:
    part: Part
    spot: Spot
    items: list[Part]
    n: int

    def __init__(self, tag: str) -> None:
        self.part = Part(tag)
        self.spot = Spot(3, Part(tag + "s"))
        self.items = [Part(tag + "1"), Part(tag + "2")]
        self.n = 0

    def __del__(self) -> None:
        self.n = -100

    @property
    def level(self) -> int:
        return self.n

    @level.setter
    def level(self, v: int) -> None:
        self.n = v

    def add(self, n: int) -> int:
        self.n += n
        return self.n + self.part.use()


def spot_total(s: Spot, n: int) -> int:
    return s.x + n + s.part.use()


def limb_total(limb: Limb | None, n: int) -> int:
    if limb is None:
        return n
    return limb.n + n + limb.part.use()


@final
class Body:
    left: Limb | None

    def __init__(self) -> None:
        self.left = Limb("k")

    def drop(self) -> int:
        self.left = None
        return 1

    def kept(self) -> int:
        if self.left is not None:
            self.left.n = 4
            return self.left.add(1) + self.left.level + limb_total(self.left, 0)
        return 0

    def receiver(self) -> int:
        return self.left.add(self.drop()) if self.left is not None else 0

    def receiver_below(self) -> int:
        return peek_and(self.left.part, self.drop()) if self.left is not None else 0

    def value_below(self) -> int:
        return spot_total(self.left.spot, self.drop()) if self.left is not None else 0

    def lent(self) -> int:
        return limb_total(self.left, self.drop()) if self.left is not None else 0

    def operand(self) -> str:
        return self.left.part.tag + str(self.drop()) if self.left is not None else ""

    def augmented(self) -> int:
        limb = self.left
        if self.left is not None:
            self.left.n += self.drop()
        return limb.n if limb is not None else -1

    def through_a_setter(self) -> int:
        limb = self.left
        if self.left is not None:
            self.left.level = 7
        return limb.level if limb is not None else -1

    def iterated(self) -> int:
        n = 0
        if self.left is not None:
            for p in self.left.items:
                self.drop()
                n += p.use()
        return n

    def in_a_comprehension(self) -> int:
        if self.left is not None:
            return sum([p.use() + self.drop() for p in self.left.items])
        return 0

    def in_a_local(self) -> int:
        left = self.left
        if left is None:
            return 0
        part = left.part
        self.drop()
        return part.use() + left.n


def peek_and(p: Part, n: int) -> int:
    return n + p.use()


def test_a_nullable_field() -> None:
    assert Body().kept() == 5 + 1 + 5 + 5 + 2
    assert Body().receiver() == 2 and Body().receiver_below() == 2 and Body().value_below() == 5
    assert Body().lent() == 2 and Body().operand() == "k1"
    assert Body().augmented() == 1 and Body().through_a_setter() == 7
    assert Body().iterated() == 2 and Body().in_a_comprehension() == 4 and Body().in_a_local() == 1


def test_borrowed() -> None:
    b = Box("a")
    assert b.reads() == 13
    assert b.stores_another_field() == 7
    assert b.lends() == 9
    assert Room("r").through_two() == 2


def test_replaced() -> None:
    assert Box("a1").stores_it() == 1
    assert Box("a2").calls_a_store() == 1
    assert Box("a3").stores_in_a_branch(True) == 1 and Box("a4").stores_in_a_branch(False) == 1
    assert Box("a5").stores_in_a_loop() == 9
    assert Box("a6").read_after_the_loop() == 1
    assert Box("a7").returned().use() == 2
    b = Box("a8")
    assert b.runs(lambda: b.replace("new")) == 1
    assert Box("a9").read_by_a_closure() == 1
    c = Box("b1")
    assert alias_stores_it(c, c) == 1


def test_the_way_to_it_replaced() -> None:
    assert Room("c1").outer_field_replaced() == 1
    assert Room("c2").in_one_chain() == 1
    assert root_bound_again(Room("c3")) == 2
    assert root_given_up() == 3


def test_replaced_by_code_it_cannot_see() -> None:
    b = Box("d1")
    _shelf.append(b)
    assert dropped_in_between(b) == 1
    _shelf.clear()
    assert Overriding("d2").calls_the_hook() == 1 and Open("d3").calls_the_hook() == 1


def test_replaced_by_another_thread() -> None:
    g = Guarded()
    t = threading.Thread(target=lambda: write(g, 3000))
    t.start()
    odd = 0
    for _ in range(3000):
        odd += (g.read() + g.read_locked()) % 2
    t.join()
    assert odd == 0 and g.read() == 5998


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_borrowed, test_borrowed.__name__)
    registry.add_test_method(test_a_nullable_field, test_a_nullable_field.__name__)
    registry.add_test_method(test_replaced, test_replaced.__name__)
    registry.add_test_method(test_the_way_to_it_replaced, test_the_way_to_it_replaced.__name__)
    registry.add_test_method(test_replaced_by_code_it_cannot_see, test_replaced_by_code_it_cannot_see.__name__)
    registry.add_test_method(test_replaced_by_another_thread, test_replaced_by_another_thread.__name__)
