# natpy-test: kind=case expect=run
# summary: refcount-elision Phase 3c -- inside a frozen region (a `for` whose body cannot change any list) a
#   list the body indexes has its storage and length read once before the loop, `L[k]` reads that storage
#   (unchecked when `k` is a range-loop variable provably in `[0, len(L))`, checked against the hoisted
#   length otherwise), and `x = L[k]` read only through `->` holds the element's raw pointee. Observationally
#   transparent: n-body style pair loops, `range(len(L))`, float lists, unprovable / negative / rebound
#   indices raising CPython's IndexError, a length read before a `pop`, a borrowed local read after its
#   loop, an escaping local, a list rebound inside the loop, and stores into fields whose old value may
#   belong to a subclass with a `__del__`. Phase 3b frozen list loops (`for x in L`) judge releases just as
#   strictly: a `__del__` that empties the iterated list while a field store or the loop's own rebinding drops
#   its object ends the iteration as in CPython, never reads freed storage.
# exercises: refcount-elision.md, control-flow.md §1a, collections.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Final, Iterator, final
import math

N_FIXED: Final = 3


class Body:
    x: float
    y: float
    vx: float
    vy: float
    mass: float

    def __init__(self, x: float, y: float, vx: float, vy: float, mass: float) -> None:
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.mass = mass

    def nudge(self) -> None:
        self.vx += 1.0


class Holder:
    last: Body
    count: int

    def __init__(self, b: Body) -> None:
        self.last = b
        self.count = 0


@final
class Cell:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


class Item:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


class Slot:
    item: Item

    def __init__(self, item: Item) -> None:
        self.item = item


_shared: list[Item] = []
_log: list[str] = []


class Loud(Item):
    def __del__(self) -> None:
        _log.append("del")


_emptied: list[Item] = []
_armed: list[bool] = [False]


class Emptier(Item):
    # Empties `_emptied` when dropped, while armed: under --no-gc (and CPython) at the store that drops it, in the
    # middle of a loop over that list; under the GC at a later collection, when it is disarmed.
    def __del__(self) -> None:
        if _armed[0]:
            _emptied.clear()
            _emptied.append(Item(1000))


def make_bodies(k: int) -> list[Body]:
    out: list[Body] = []
    for i in range(k):
        out.append(Body(float(i) * 1.5, 2.0 - float(i), 0.1 * float(i), -0.2, 1.0 + float(i)))
    return out


# ---- positive shapes ----

def advance(bodies: list[Body], dt: float, steps: int) -> None:
    n = len(bodies)
    for _ in range(steps):
        for i in range(n):
            bi = bodies[i]
            for j in range(i + 1, n):
                bj = bodies[j]
                dx = bi.x - bj.x
                dy = bi.y - bj.y
                d2 = dx * dx + dy * dy + 0.01
                mag = dt / (d2 * math.sqrt(d2))
                mi = bi.mass * mag
                mj = bj.mass * mag
                bi.vx -= dx * mj
                bi.vy -= dy * mj
                bj.vx += dx * mi
                bj.vy += dy * mi
        for b in bodies:
            b.x += dt * b.vx
            b.y += dt * b.vy


def energy(bodies: list[Body]) -> float:
    e = 0.0
    n = len(bodies)
    for i in range(n):
        bi = bodies[i]
        e += 0.5 * bi.mass * (bi.vx * bi.vx + bi.vy * bi.vy)
        for j in range(i + 1, n):
            bj = bodies[j]
            dx = bi.x - bj.x
            dy = bi.y - bj.y
            e -= bi.mass * bj.mass / math.sqrt(dx * dx + dy * dy + 0.01)
    return e


def direct_len(bodies: list[Body]) -> float:
    t = 0.0
    for i in range(len(bodies)):
        b = bodies[i]
        t += b.x
    return t


def float_dot(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    t = 0.0
    for i in range(n):
        t += xs[i] * ys[i]          # ys's length is not n: checked against its own hoisted length
    return t


def final_cells(cells: list[Cell]) -> int:
    t = 0
    for i in range(len(cells)):
        c = cells[i]
        c.v += 1
        t += c.v
    return t


# ---- checked reads: the index is not provably in range ----

def fixed_count(bodies: list[Body]) -> float:
    t = 0.0
    for i in range(N_FIXED):
        b = bodies[i]
        t += b.mass
    return t


def from_end(bodies: list[Body]) -> float:
    n = len(bodies)
    t = 0.0
    for i in range(n):
        b = bodies[n - 1 - i]      # in range, but not a shape the analysis proves: checked
        t = t * 2.0 + b.mass
    return t


def negative(bodies: list[Body]) -> float:
    t = 0.0
    for i in range(1, 3):
        b = bodies[-i]             # normalization kept
        t += b.mass
    return t


def rebound_index(bodies: list[Body]) -> float:
    n = len(bodies)
    t = 0.0
    for i in range(n):
        i += 1                      # rebinds the loop variable: the last read is out of range
        b = bodies[i]
        t += b.mass
    return t


def stale_length(bodies: list[Body]) -> float:
    n = len(bodies)
    bodies.pop()                    # the length read above no longer bounds the list
    t = 0.0
    for i in range(n):
        b = bodies[i]
        t += b.mass
    return t


def start_unknown(bodies: list[Body], s: int) -> float:
    n = len(bodies)
    t = 0.0
    for i in range(s, n):           # `s` may be negative
        b = bodies[i]
        t += b.mass
    return t


# ---- shapes that must not borrow or must not form a region ----

def calls_method(bodies: list[Body]) -> float:
    n = len(bodies)
    t = 0.0
    for i in range(n):
        b = bodies[i]
        b.nudge()                   # user code: not a region
        t += b.vx
    return t


def subscript_store(bodies: list[Body], spare: Body) -> float:
    n = len(bodies)
    t = 0.0
    for i in range(n):
        b = bodies[i]
        bodies[i] = spare           # replaces the element: not a region
        t += b.mass + bodies[i].mass
    return t


def escapes_to_field(bodies: list[Body], h: Holder) -> float:
    n = len(bodies)
    t = 0.0
    for i in range(n):
        b = bodies[i]
        h.last = b                  # escapes (and the field's old value may be a subclass): no borrow
        t += b.mass
    return t


def escapes_to_list(bodies: list[Body], out: list[Body]) -> float:
    n = len(bodies)
    t = 0.0
    for i in range(n):
        b = bodies[i]
        out.append(b)
        t += b.mass
    return t


def escapes_by_return(bodies: list[Body], limit: float) -> Body | None:
    n = len(bodies)
    for i in range(n):
        b = bodies[i]
        if b.mass > limit:
            return b
    return None


def keep(b: Body, h: Holder) -> None:
    h.last = b


def escapes_to_call(bodies: list[Body], h: Holder) -> float:
    n = len(bodies)
    t = 0.0
    for i in range(n):
        b = bodies[i]
        keep(b, h)
        t += b.mass
    return t


def list_rebound(bodies: list[Body], other: list[Body]) -> float:
    n = len(bodies)
    t = 0.0
    for i in range(n):
        b = bodies[i]
        t += b.mass
        bodies = other
    return t


def read_after_loop(bodies: list[Body]) -> float:
    n = len(bodies)
    t = 0.0
    b = bodies[0]
    for i in range(n):
        b = bodies[i]
        t += b.mass
    return t + b.mass


def field_release(items: list[Item], s: Slot, spare: Item) -> int:
    n = len(items)
    t = 0
    for i in range(n):
        x = items[i]
        s.item = spare              # the old value may be a subclass with a `__del__`: not a region
        t += x.v
    return t


def list_loop_field_release(s: Slot, spare: Item) -> int:
    t = 0
    for x in _emptied:
        s.item = spare              # the old value may be an Emptier: the loop must re-read the list
        t += x.v
    return t


def list_loop_target_release(k: int) -> int:
    t = 0
    x: Item = Emptier(k)
    t += x.v
    for x in _emptied:              # the first iteration drops the Emptier bound before the loop
        t += x.v
    return t


def gen_masses(bodies: list[Body]) -> Iterator[float]:
    n = len(bodies)
    for i in range(n):
        b = bodies[i]               # a generator frame: no region, no borrow
        yield b.mass


# ---- tests ----

def test_pair_loops() -> None:
    bodies = make_bodies(5)
    e0 = energy(bodies)
    advance(bodies, 0.01, 50)
    e1 = energy(bodies)
    assert f"{e0:.9f}" == "-31.693748791", f"{e0:.9f}"
    print(f"{e0:.9f} {e1:.9f}")
    print(f"{direct_len(bodies):.6f}")
    assert float_dot([1.0, 2.0, 3.0], [4.0, 5.0, 6.0]) == 32.0
    try:
        float_dot([1.0, 2.0, 3.0], [4.0, 5.0])
        assert False
    except IndexError as ex:
        assert str(ex) == "list index out of range"
    cells = [Cell(1), Cell(2), Cell(3)]
    assert final_cells(cells) == 9 and cells[2].v == 4


def test_checked_reads() -> None:
    bodies = make_bodies(4)
    assert fixed_count(bodies) == 1.0 + 2.0 + 3.0
    try:
        fixed_count(make_bodies(2))
        assert False
    except IndexError:
        pass
    assert from_end(bodies) == ((4.0 * 2.0 + 3.0) * 2.0 + 2.0) * 2.0 + 1.0
    assert negative(bodies) == 4.0 + 3.0
    try:
        rebound_index(bodies)
        assert False
    except IndexError:
        pass
    try:
        stale_length(make_bodies(3))
        assert False
    except IndexError as ex:
        assert str(ex) == "list index out of range"
    assert start_unknown(bodies, 2) == 3.0 + 4.0
    assert start_unknown(bodies, -2) == 3.0 + 4.0 + 1.0 + 2.0 + 3.0 + 4.0


def test_not_borrowed() -> None:
    bodies = make_bodies(3)
    assert abs(calls_method(bodies) - 3.3) < 1e-12
    spare = Body(0.0, 0.0, 0.0, 0.0, 9.0)
    assert subscript_store(make_bodies(3), spare) == 1.0 + 9.0 + 2.0 + 9.0 + 3.0 + 9.0
    h = Holder(spare)
    assert escapes_to_field(bodies, h) == 6.0 and h.last is bodies[2]
    out: list[Body] = []
    assert escapes_to_list(bodies, out) == 6.0 and len(out) == 3 and out[1] is bodies[1]
    found = escapes_by_return(bodies, 1.5)
    assert found is not None and found is bodies[1]
    assert escapes_by_return(bodies, 10.0) is None
    h2 = Holder(spare)
    assert escapes_to_call(bodies, h2) == 6.0 and h2.last is bodies[2]
    assert list_rebound(bodies, make_bodies(4)) == 1.0 + 2.0 + 3.0
    assert read_after_loop(bodies) == 6.0 + 3.0
    total = 0.0
    for m in gen_masses(bodies):
        total += m
    assert total == 6.0


def test_field_release() -> None:
    _shared.clear()
    for i in range(3):
        _shared.append(Item(i + 1))
    s = Slot(Loud(0))
    assert field_release(_shared, s, Item(7)) == 6
    assert len(_log) <= 1


def _fill_emptied() -> None:
    _emptied.clear()
    for i in range(4):
        _emptied.append(Item(i))


def test_list_loop_release() -> None:
    # CPython and --no-gc run the __del__ at the store: the loop sees the emptied list after one element (0, then
    # the end). The GC finalizes later, so the loop sums all four (6). Freed storage would give anything else.
    _fill_emptied()
    _armed[0] = True
    t = list_loop_field_release(Slot(Emptier(-1)), Item(7))
    _armed[0] = False
    assert t == 0 or t == 6
    _fill_emptied()
    _armed[0] = True
    t = list_loop_target_release(100)
    _armed[0] = False
    # 100 + 0 (the list now holds one element, already passed) or 100 + 0 + 1 + 2 + 3 under the GC.
    assert t == 100 or t == 106


class Appender:
    xs: list[int]

    def __init__(self, xs: list[int]) -> None:
        self.xs = xs

    def __iadd__(self, n: int) -> Appender:
        for i in range(n):
            self.xs.append(i)
        return self


def repeat_alias(xs: list[int], ys: list[int]) -> int:
    total = 0
    for i in range(3):
        total += xs[i]
        ys *= 2
        total += len(xs)
    return total


def clear_alias(xs: list[int], ys: list[int]) -> int:
    n = 0
    for x in xs:
        n += x
        if n > 2:
            ys *= 0
    return n


def extend_alias(xs: list[str], ys: list[str]) -> int:
    total = 0
    for i in range(3):
        total += len(xs[i]) + len(xs)
        ys += "abcdefgh"
    return total


def append_through(xs: list[int], acc: Appender) -> int:
    total = 0
    for i in range(3):
        total += xs[i] + len(xs)
        acc += 100
    return total


def test_in_place_operators_change_an_aliased_list() -> None:
    a = [1, 2, 3]
    assert repeat_alias(a, a) == 48 and len(a) == 24
    b = [1, 2, 3]
    assert clear_alias(b, b) == 3 and len(b) == 0
    c = ["p", "q", "r"]
    assert extend_alias(c, c) == 36 and len(c) == 27
    d = [1, 2, 3]
    assert append_through(d, Appender(d)) == 315 and len(d) == 303


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_pair_loops, test_pair_loops.__name__)
    registry.add_test_method(test_checked_reads, test_checked_reads.__name__)
    registry.add_test_method(test_not_borrowed, test_not_borrowed.__name__)
    registry.add_test_method(test_field_release, test_field_release.__name__)
    registry.add_test_method(test_list_loop_release, test_list_loop_release.__name__)
    registry.add_test_method(test_in_place_operators_change_an_aliased_list,
                              test_in_place_operators_change_an_aliased_list.__name__)
