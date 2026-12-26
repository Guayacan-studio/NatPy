# natpy-test: kind=case expect=run
# summary: an `__eq__` that takes None or only its own class, None as a key and as an element, an event's `+=`, operators of a bounded type parameter, loops that reuse a name
# exercises: 03-semantics/operators-dunders.md, 01-type-system/generics.md, 03-semantics/control-flow.md
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum
from typing import Callable, Protocol

from natpy import value_type
from test_registry import ITestRegistry


class Ranked:
    v: int
    def __init__(self, v: int) -> None:
        self.v = v
    def __eq__(self, o: Ranked) -> bool:
        print("asked", self.v, o.v)
        return self.v <= o.v


class RankedKid(Ranked):
    pass


class IsNone:
    def __init__(self) -> None:
        pass
    def __eq__(self, o: object | None) -> bool:
        return o is None


class Event:
    hs: list[Callable[[int], None]]
    def __init__(self) -> None:
        self.hs = []
    def __iadd__(self, h: Callable[[int], None]) -> Event:
        self.hs.append(h)
        return self
    def __isub__(self, h: Callable[[int], None]) -> Event:
        self.hs.remove(h)
        return self
    def __or__(self, h: Callable[[int], None]) -> Event:
        self.hs.append(h)
        return self
    def fire(self, n: int) -> None:
        for h in self.hs:
            h(n)


def show(n: int) -> None:
    print("show", n)


class Window:
    e: Event
    k: int
    def __init__(self) -> None:
        self.e = Event()
        self.k = 5
        self.e += self.on
        self.e += lambda n: print("lam", n + self.k)
    def on(self, n: int) -> None:
        print("on", n)


class Keyed:
    d: list[str]
    def __init__(self) -> None:
        self.d = []
    def __getitem__(self, k: int | None) -> str:
        return "none" if k is None else str(k)
    def __setitem__(self, k: int | None, v: int | None) -> None:
        self.d.append(f"{k}={v}")
    def __delitem__(self, k: int | None) -> None:
        self.d.append(f"del {k}")
    def __contains__(self, k: int | None) -> bool:
        return k is None


class ByKeyed:
    def __getitem__(self, k: Keyed | None) -> str:
        return "none" if k is None else "v"
    def __contains__(self, k: Keyed | None) -> bool:
        return k is None


class Num:
    v: int
    def __init__(self, v: int) -> None:
        self.v = v
    def __lt__(self, o: Num) -> bool:
        return self.v < o.v
    def __add__(self, o: Num) -> Num:
        return Num(self.v + o.v)
    def __mul__(self, o: int) -> Num:
        return Num(self.v * o)


class NumKid(Num):
    pass


class AtLeast:
    v: int
    def __init__(self, v: int) -> None:
        self.v = v
    def __ge__(self, o: AtLeast) -> bool:
        return self.v >= o.v


def both_ways[T: Num](x: T, y: Num) -> str:
    return f"{x < y} {y < x} {x > y} {y > x} {(x + y).v} {(y + x).v} {(x * 3).v}"


def two_parameters[T: Num, U: Num](x: T, y: U) -> str:
    return f"{x < y} {y < x} {(x + y).v}"


def only_ge[T: AtLeast](x: T, y: T, z: AtLeast) -> str:
    return f"{x >= y} {x <= y} {x >= z} {z >= x} {z <= x}"


class Weight:
    v: int
    def __init__(self, v: int) -> None:
        self.v = v
    def __eq__(self, o: object) -> bool:
        return isinstance(o, Weight) and self.v == o.v
    def __lt__(self, o: Weight) -> bool:
        return self.v < o.v
    def __gt__(self, o: int) -> bool:
        return self.v > o


class WeightKid(Weight):
    pass


class TakesAny:
    def __lt__(self, o: object) -> bool:
        return True
    def __add__(self, o: object) -> str:
        return str(o)


@value_type
@dataclass
class Point:
    x: int
    def __lt__(self, o: Point) -> bool:
        return self.x < o.x
    def __add__(self, o: Point) -> Point:
        return Point(self.x + o.x)


def eqs[T: Weight, U: Weight](x: T, y: Weight, z: U, m: Weight | None) -> str:
    return f"{x == y} {y == x} {x != z} {x == z} {x == m} {m == x} {x > 1} {1 < x}"


def anys[T: TakesAny](x: T, o: object, n: int) -> str:
    return f"{x < o} {x < n} {x + n} {x + o} {x < x}"


def vals[T: Point](x: T, p: Point) -> str:
    return f"{x < p} {p < x} {x > p} {(x + p).x} {(p + x).x} {x == p}"


def sort2[T: Weight](xs: list[T], a: Weight) -> int:
    n = 0
    for x in xs:
        if x < a:
            n += 1
    return n


def test_equality_asked_of_either() -> None:
    a: object = Ranked(1)
    b: object = RankedKid(2)
    print(b == a, [b] == [a], (b, 1) == (a, 1), b != a)
    x = IsNone()
    xs = [x]
    print(None in xs, xs.count(None), xs.index(None), {"a": None} == {"a": x}, {"a": x} == {"a": None}, [None] == [x], (None,) == (x,))
    o: object = x
    n: object | None = None
    print(o == n, n == o, None in (x,), [o] == [n])


def test_event_handlers() -> None:
    w = Window()
    w.e += show
    w.e.fire(1)
    w.e -= show
    w.e.fire(2)
    e = Event()
    e += show
    e += lambda n: print(n * 2)
    f = e | show
    f |= show
    es = [e]
    es[0] += show
    e.fire(3)


def test_none_as_a_key() -> None:
    v = Keyed()
    print(v[None], v[1], None in v, 1 in v, None not in v)
    v[None] = 3
    v[2] = None
    v[None] = None
    del v[None]
    print(v.d)
    r = ByKeyed()
    print(r[None], r[v], None in r)
    n: int | None = None
    print(v[n], n in v)


class Smaller:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __lt__(self, o: Smaller) -> bool:
        return self.n < o.n


class AlsoEqual(Smaller):
    def __le__(self, o: Smaller) -> bool:
        return self.n <= o.n


class Splits:
    def __divmod__(self, o: int) -> str:
        return f"split by {o}"


class SplitsBy:
    def __rdivmod__(self, o: Smaller) -> str:
        return f"split of {o.n}"


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Adds(Protocol):
    def __add__(self, o: object, /) -> str: ...
    def __sub__(self, o: object, /) -> str: ...
    def __mul__(self, o: object, /) -> str: ...


class Joins:
    def __add__(self, o: object) -> str:
        return f"+{o}"

    def __sub__(self, o: object) -> str:
        return f"-{o}"

    def __mul__(self, o: object) -> str:
        return f"*{o}"


def joins[T: Adds](x: T, o: object) -> str:
    return x + o + (x + 3) + (x - 2.5) + (x * True)


class Mode(StrEnum):
    READ = "r"


def mode_name[T: Mode](x: T) -> str:
    return "mode " + str(x)


def at_most[T: Smaller](x: T, y: T) -> bool:
    return x <= y


def level_below[T: Level](x: T, y: Level) -> bool:
    return x < y


def splits[T: Splits, U: SplitsBy, V: Smaller](x: T, y: U, z: V) -> str:
    return divmod(x, 2) + ", " + divmod(z, y)


def test_bounded_operators() -> None:
    print(at_most(AlsoEqual(1), AlsoEqual(1)), level_below(Level.LOW, Level.HIGH))
    print(mode_name(Mode.READ), joins(Joins(), "o"), splits(Splits(), SplitsBy(), Smaller(4)))
    print(both_ways(NumKid(1), Num(2)), both_ways(Num(1), NumKid(2)), two_parameters(NumKid(1), Num(2)), only_ge(AtLeast(1), AtLeast(2), AtLeast(3)))


def test_bounded_equality_values_and_boxes() -> None:
    print(eqs(WeightKid(1), Weight(1), Weight(2), None), anys(TakesAny(), "o", 3), vals(Point(1), Point(2)), sort2([WeightKid(1), WeightKid(5)], Weight(3)))


def test_loops_that_reuse_a_name() -> None:
    for y in (1, None):
        print(y)
    for y in ("a", 2.5):
        print(y)
    for z in [1, None]:
        print(z)
    for z in ("a", 2.5):
        print(z)
    for w in (1, None, 3):
        print(w)
    for w in (1, 2.5):
        print(w)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_equality_asked_of_either, test_equality_asked_of_either.__name__)
    registry.add_test_method(test_event_handlers, test_event_handlers.__name__)
    registry.add_test_method(test_none_as_a_key, test_none_as_a_key.__name__)
    registry.add_test_method(test_bounded_operators, test_bounded_operators.__name__)
    registry.add_test_method(test_bounded_equality_values_and_boxes, test_bounded_equality_values_and_boxes.__name__)
    registry.add_test_method(test_loops_that_reuse_a_name, test_loops_that_reuse_a_name.__name__)
