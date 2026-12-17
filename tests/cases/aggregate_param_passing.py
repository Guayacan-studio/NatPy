# natpy-test: kind=case expect=run
# summary: a fixed tuple or @value_type parameter is always a `const T&`, whatever its size, and Python still
#   sees value semantics: a callee that reassigns or writes through its parameter works
#   on its own copy; a caller whose argument the call could change (a module global the callee rebinds, a field it
#   reassigns through another reference, a list element it overwrites while the list grows, a walrus among the
#   same call's arguments) passes a copy, so the callee still reads the value it was called with. Free functions,
#   methods, static methods, defaults and keywords, a function taken as a `Callable`, a virtual override (also of
#   a generic base's `T` slot, which stays by value), a generator whose argument is a temporary (by value: its
#   frame outlives the call), and small tuples and value types, which are `const T&` too.
# exercises: 01-type-system/value-vs-reference.md §4a, 02-runtime-library/tuple.md,
#   03-semantics/functions-and-calls.md, 99-codegen-reference/mapping-tables.md

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterator

from natpy import value_type
from test_registry import ITestRegistry


@dataclass(frozen=True)
@value_type
class Body:  # `const Body&`
    x: float
    y: float
    z: float
    vx: float
    vy: float
    vz: float
    mass: float

    def heavier(self, other: Body) -> bool:
        return self.mass > other.mass


@dataclass(frozen=True)
@value_type
class Small:  # small, still `const Small&`
    a: float
    b: float


@dataclass(frozen=True)
@value_type
class Named:  # holds a `str`: `const Named&`
    name: str
    n: int


@dataclass
@value_type
class Cell:  # not frozen: the body may write its fields
    v: float
    w: float
    z: float


type Trio = tuple[float, float, float]  # `const std::tuple<double, double, double>&`
type Pair = tuple[int, int]  # small, still `const std::tuple<int64_t, int64_t>&`
type Bodies = tuple[Body, Body, Body]


def body(mass: float) -> Body:
    return Body(1.0, 2.0, 3.0, 0.5, 0.25, 0.125, mass)


def bodies_mass(bs: Bodies) -> float:
    total = 0.0
    for b in bs:
        total += b.mass
    return total


def trio_sum(t: Trio) -> float:
    return t[0] + t[1] + t[2]


def pair_sum(p: Pair) -> int:
    return p[0] + p[1]


def scaled(t: Trio = (1.0, 2.0, 3.0), k: float = 2.0) -> float:
    return trio_sum(t) * k


def grow_small(s: Small) -> Small:
    s = Small(s.a + 1.0, s.b)  # a `const Small&` reassigned: the callee's own copy
    return s


def swap_pair(p: Pair) -> Pair:
    p = (p[1], p[0])
    return p


def named_label(n: Named) -> str:
    return n.name + ":" + str(n.n)


# --- the callee writes its own parameter ------------------------------------------------------------------------

def reassign_trio(t: Trio) -> float:
    t = (t[0] * 10.0, t[1], t[2])
    return t[0]


def reassign_body(b: Body) -> float:
    b = body(b.mass + 1.0)
    return b.mass


def swap_first(a: Trio, b: Trio) -> float:
    a, b = b, a
    return a[0] - b[0]


def bump(c: Cell) -> float:
    c.v += 1.0
    c.w = c.v * 2.0
    return c.v + c.w + c.z


def walk(bs: Bodies, steps: int) -> float:
    for _ in range(steps):
        bs = (bs[1], bs[2], bs[0])
    return bs[0].mass


def test_callee_writes_its_own_copy() -> None:
    t: Trio = (1.0, 2.0, 3.0)
    assert reassign_trio(t) == 10.0
    assert t == (1.0, 2.0, 3.0)
    b = body(4.0)
    assert reassign_body(b) == 5.0
    assert b.mass == 4.0
    assert swap_first((1.0, 0.0, 0.0), (7.0, 0.0, 0.0)) == 6.0
    assert bump(Cell(1.0, 2.0, 3.0)) == 9.0
    bs: Bodies = (body(1.0), body(2.0), body(3.0))
    assert walk(bs, 4) == 2.0
    assert bodies_mass(bs) == 6.0
    assert bs[0].mass == 1.0


def test_values_and_temporaries() -> None:
    assert bodies_mass((body(1.0), body(2.0), body(3.5))) == 6.5
    assert trio_sum((0.5, 1.5, 2.0)) == 4.0
    assert pair_sum((3, 4)) == 7
    assert scaled() == 12.0
    assert scaled(k=3.0) == 18.0
    assert scaled(t=(2.0, 2.0, 2.0)) == 12.0
    small = Small(1.0, 2.0)
    assert grow_small(small).a == 2.0 and small.a == 1.0
    pair: Pair = (1, 2)
    assert swap_pair(pair) == (2, 1) and pair == (1, 2)
    assert named_label(Named("n", 3)) == "n:3"
    assert body(2.0).heavier(body(1.0))


# --- the call could change the caller's own object -------------------------------------------------------------

G_BODY: Body = body(1.0)
G_TRIO: Trio = (1.0, 2.0, 3.0)


def rebind_globals_then_read(b: Body, t: Trio) -> float:
    global G_BODY, G_TRIO
    G_BODY = body(99.0)
    G_TRIO = (90.0, 90.0, 90.0)
    return b.mass + t[0]


class World:
    sun: Body
    span: Trio

    def __init__(self) -> None:
        self.sun = body(7.0)
        self.span = (1.0, 1.0, 1.0)

    def replace(self) -> None:
        self.sun = body(70.0)
        self.span = (5.0, 5.0, 5.0)

    def observe_own(self) -> float:
        return observe(self, self.sun, self.span)


def observe(w: World, b: Body, t: Trio) -> float:
    w.replace()
    return b.mass + t[2]


def outgrow(b: Body, bs: list[Body]) -> float:
    for i in range(64):
        bs.append(body(float(i)))
    bs[0] = body(-1.0)
    return b.mass


def first_then_second(a: Body, b: Body) -> float:
    return a.mass * 10.0 + b.mass


def test_caller_copies_what_the_call_can_change() -> None:
    global G_BODY, G_TRIO
    assert rebind_globals_then_read(G_BODY, G_TRIO) == 2.0
    assert G_BODY.mass == 99.0 and G_TRIO[0] == 90.0
    G_BODY = body(1.0)
    G_TRIO = (1.0, 2.0, 3.0)

    w = World()
    assert observe(w, w.sun, w.span) == 8.0
    assert w.sun.mass == 70.0
    w2 = World()
    assert w2.observe_own() == 8.0

    xs = [body(5.0)]
    assert outgrow(xs[0], xs) == 5.0
    assert xs[0].mass == -1.0 and len(xs) == 65

    cur = body(1.0)
    assert first_then_second(cur, (cur := body(2.0))) == 12.0
    assert cur.mass == 2.0


# --- methods, overrides, function values, generators ------------------------------------------------------------

class Scale:
    factor: float

    def __init__(self, factor: float) -> None:
        self.factor = factor

    def weigh(self, b: Body, t: Trio) -> float:
        return b.mass * self.factor + t[0]

    @staticmethod
    def total(bs: Bodies) -> float:
        return bodies_mass(bs)


class BiasedScale(Scale):
    def weigh(self, b: Body, t: Trio) -> float:
        b = body(b.mass + 100.0)  # the override reassigns where the base does not
        return b.mass + t[1]


class Sink[T]:
    def put(self, v: T) -> str:
        return "sink"


class BodySink(Sink[Body]):
    def put(self, v: Body) -> str:
        return "body " + str(v.mass)


class TrioSink(Sink[Trio]):
    def put(self, v: Trio) -> str:
        return "trio " + str(v[2])


def apply(f: Callable[[Trio], float], t: Trio) -> float:
    return f(t)


def coords(b: Body) -> Iterator[float]:
    yield b.x
    yield b.mass


def test_methods_overrides_and_function_values() -> None:
    s: Scale = Scale(2.0)
    t: Trio = (1.0, 2.0, 3.0)
    assert s.weigh(body(3.0), t) == 7.0
    biased: Scale = BiasedScale(2.0)
    assert biased.weigh(body(3.0), t) == 105.0
    assert Scale.total((body(1.0), body(1.0), body(1.0))) == 3.0
    sinks: list[Sink[Body]] = [Sink[Body](), BodySink()]
    assert [k.put(body(4.0)) for k in sinks] == ["sink", "body 4.0"]
    trio_sink: Sink[Trio] = TrioSink()
    assert trio_sink.put(t) == "trio 3.0"

    f: Callable[[Trio], float] = trio_sum
    assert f(t) == 6.0
    assert apply(trio_sum, G_TRIO) == 6.0
    assert apply(lambda u: u[2] * 2.0, t) == 6.0

    gen = coords(body(8.0))
    noise = [body(float(i)) for i in range(32)]
    assert list(gen) == [1.0, 8.0]
    assert len(noise) == 32


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_callee_writes_its_own_copy, test_callee_writes_its_own_copy.__name__)
    registry.add_test_method(test_values_and_temporaries, test_values_and_temporaries.__name__)
    registry.add_test_method(test_caller_copies_what_the_call_can_change,
                             test_caller_copies_what_the_call_can_change.__name__)
    registry.add_test_method(test_methods_overrides_and_function_values,
                             test_methods_overrides_and_function_values.__name__)
