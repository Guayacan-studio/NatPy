# natpy-test: kind=case expect=run
# summary: a @value_type's `self` as a value -- to a builtin, an f-string, a function, a container, a comparison -- and
#   an Enum member's in its class's methods; a @value_type with its own `__init__`, @dataclass or not
# exercises: 01-type-system/value-vs-reference.md §2a, §4, §7

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum

from natpy import value_type

from test_registry import ITestRegistry


@value_type
@dataclass
class V:
    n: int

    def __repr__(self) -> str:
        return f"V<{self.n}>"

    def __float__(self) -> float:
        return self.n / 2

    def __int__(self) -> int:
        return self.n

    def __bool__(self) -> bool:
        return self.n != 0

    def __len__(self) -> int:
        return self.n

    def __abs__(self) -> V:
        return V(abs(self.n))

    def __hash__(self) -> int:
        return self.n

    def __format__(self, spec: str) -> str:
        return format(float(self), spec) if spec else str(self)

    def texts(self) -> list[str]:
        return [repr(self), str(self), f"{self}|{self!r}|{self:.1f}", "{}".format(self), "%s" % (self,), show(self)]

    def numbers(self) -> list[float]:
        return [float(self), int(self), len(self), hash(self), abs(self).n, 1 if self else 0, 1 if not self else 0]

    def held(self) -> list[V]:
        return [self]

    def boxed(self) -> object:
        return self

    def of_type(self) -> bool:
        return isinstance(self, V)

    def find(self, d: dict[V, str]) -> str | None:
        return d[self] if self in d else d.get(self)

    def store(self, d: dict[V, str]) -> None:
        d[self] = "s"

    def larger(self, o: V) -> V:
        return sorted([self, o], key=lambda v: v.n)[-1]

    def same(self, o: V) -> bool:
        return self == o and o == self


def show(v: V) -> str:
    return "s" + str(v)


class State(Enum):
    IDLE = "idle"
    CLOSED = "closed"

    def label(self) -> str:
        return LABELS[self]

    @property
    def final(self) -> bool:
        return self is State.CLOSED

    def idle(self) -> bool:
        return self == State.IDLE and self in (State.IDLE,) and self in [State.IDLE]

    def text(self) -> str:
        return f"{self}/{describe(self)}/{self.name}/{self!r}"

    def other(self) -> State:
        return State.CLOSED if self is State.IDLE else self


def describe(s: State) -> str:
    return s.value


LABELS: dict[State, str] = {State.IDLE: "Idle", State.CLOSED: "Closed"}


@value_type
class Frac:
    num: int
    den: int

    def __init__(self, num: int, den: int = 1) -> None:
        if den < 0:
            num = -num
            den = -den
        self.num = num
        self.den = den

    def times(self, k: int) -> Frac:
        return Frac(self.num * k, den=self.den)


@value_type
@dataclass
class Span:
    lo: int
    hi: int
    tags: list[str]

    def __init__(self, a: int, b: int) -> None:
        if a > b:
            raise ValueError("empty")
        self.lo, self.hi = a, b
        self.tags = []
        for i in range(a, b):
            self.tags.append(str(i))


class Owner:
    frac: Frac

    def __init__(self) -> None:
        self.frac = Frac(1, -3)


@value_type
@dataclass
class Mod10:
    n: int

    def __eq__(self, o: object) -> bool:
        return isinstance(o, Mod10) and o.n % 10 == self.n % 10

    def __hash__(self) -> int:
        return hash(self.n % 10)

    def __lt__(self, o: object) -> bool:
        return isinstance(o, Mod10) and self.n < o.n

    def __iter__(self) -> Iterator[int]:
        yield self.n
        yield self.n + 1

    def __contains__(self, k: int) -> bool:
        return k in (self.n, self.n + 1)

    def total(self) -> int:
        t = 0
        for x in self:
            t += x
        return t + (100 if 5 in self else 0) + sum([y for y in self])


def test_self_in_builtins() -> None:
    assert V(3).texts() == ["V<3>", "V<3>", "V<3>|V<3>|1.5", "V<3>", "V<3>", "sV<3>"]
    assert V(4).numbers() == [2.0, 4.0, 4.0, 4.0, 4.0, 1.0, 0.0]
    assert V(0).numbers()[5:] == [0.0, 1.0]


def test_self_as_value() -> None:
    v = V(3)
    assert str(v.held()) == "[V<3>]"
    assert str(v.boxed()) == "V<3>"
    assert v.of_type()
    d = {V(3): "x"}
    assert v.find(d) == "x"
    assert V(9).find(d) is None
    V(9).store(d)
    assert V(9).find(d) == "s"
    assert v.larger(V(8)).n == 8
    assert v.same(V(3))
    assert not v.same(V(4))


def test_enum_self() -> None:
    assert State.IDLE.label() == "Idle"
    assert State.CLOSED.final
    assert not State.IDLE.final
    assert State.IDLE.idle()
    assert not State.CLOSED.idle()
    assert State.IDLE.text() == "State.IDLE/idle/IDLE/<State.IDLE: 'idle'>"
    assert State.IDLE.other() is State.CLOSED


def test_own_init() -> None:
    f = Frac(1, -2)
    assert (f.num, f.den) == (-1, 2)
    assert Frac(3).den == 1
    assert Frac(den=4, num=3).den == 4
    assert f.times(3).num == -3
    assert Owner().frac.den == 3
    s = Span(1, 3)
    assert (s.lo, s.hi, s.tags) == (1, 3, ["1", "2"])
    assert repr(s) == "Span(lo=1, hi=3, tags=['1', '2'])"
    try:
        Span(3, 1)
        assert False
    except ValueError as e:
        assert str(e) == "empty"


def test_comparison_with_object_parameter() -> None:
    a = Mod10(1)
    assert a == Mod10(11)
    assert a != Mod10(2)
    assert not a != Mod10(11)
    assert {a: 1}.get(Mod10(21)) == 1
    assert a in [Mod10(31)]
    assert a < Mod10(2)
    assert Mod10(2) > a
    assert max(a, Mod10(7)).n == 7
    assert (a, 1) == (Mod10(11), 1)
    o: object = a
    p: object = Mod10(11)
    assert o == p


def test_iterate_self() -> None:
    assert Mod10(1).total() == 6
    assert Mod10(5).total() == 122


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_self_in_builtins, test_self_in_builtins.__name__)
    registry.add_test_method(test_self_as_value, test_self_as_value.__name__)
    registry.add_test_method(test_enum_self, test_enum_self.__name__)
    registry.add_test_method(test_own_init, test_own_init.__name__)
    registry.add_test_method(test_comparison_with_object_parameter, test_comparison_with_object_parameter.__name__)
    registry.add_test_method(test_iterate_self, test_iterate_self.__name__)
