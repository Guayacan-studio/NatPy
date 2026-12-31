# natpy-test: kind=case expect=run
# summary: `match` where several rules meet -- a user's own Sequence, array, generic lists, nested matches, a loop's `break`
#   and `else`, a global subject, names that rebind the subject, tuple displays over fields, overload bodies, value
#   types inside an `object`, bound methods of what a pattern reads
# exercises: 03-semantics/pattern-matching.md

from __future__ import annotations
from array import array
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from enum import Enum, IntEnum
from typing import Final, SupportsIndex, overload

from natpy import value_type
from test_registry import ITestRegistry

LIMIT: Final = 3
shape_count: int = 0


class K(Enum):
    A = "a"
    B = "b"


class Lv(IntEnum):
    X = 1
    Y = 2


class Base:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class Sub(Base):
    pass


class Seq(Sequence[int]):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __len__(self) -> int:
        return self.n

    @overload
    def __getitem__(self, i: int) -> int: ...
    @overload
    def __getitem__(self, i: SupportsIndex) -> int: ...
    @overload
    def __getitem__(self, i: slice) -> Sequence[int]: ...
    def __getitem__(self, i: int | SupportsIndex | slice) -> int | Sequence[int]:
        match i:
            case int():
                return i * 10 if i >= 0 else (self.n + i) * 10
            case slice():
                return [x * 10 for x in range(self.n)][i]
            case _:
                return i.__index__()

    def __reversed__(self) -> Iterator[int]:
        for i in range(self.n):
            yield i * 10

    def __iter__(self) -> Iterator[int]:
        for i in range(self.n):
            yield i * 10

    def __contains__(self, x: object) -> bool:
        return False


def pair(b: Base | None, flag: bool) -> str:
    match b, flag:
        case None, True:
            return "none true"
        case Sub(n=n), _:
            return f"sub {n}"
        case Base() as x, False:
            return f"base {x.n}"
        case _:
            return "rest"


def own_sequence(s: Seq) -> str:
    match s:
        case []:
            return "empty"
        case [a]:
            return f"one {a}"
        case [a, *mid, z]:
            return f"{a} {mid} {z}"


def packed(a: array[int]) -> int:
    match a:
        case [1, *_, last]:
            return last
        case _:
            return -1


def last_of[T](xs: list[T], d: T) -> T:
    match xs:
        case [x]:
            return x
        case [_, *_, x]:
            return x
        case _:
            return d


def nested(k: K, lv: Lv) -> int:
    match k:
        case K.A:
            match lv:
                case Lv.X:
                    return 1
                case Lv.Y:
                    return 2
        case K.B:
            return 3


def tally(xs: list[tuple[str, int]]) -> int:
    total = 0
    for x in xs:
        match x:
            case ("add", n):
                total += n
            case ("sub", n):
                total -= n
            case (name, 0) | (name, 1):
                total += len(name)
            case _:
                break
    else:
        total += 1000
    return total


def count_up() -> int:
    global shape_count
    match shape_count:
        case 0:
            shape_count = 5
        case n:
            shape_count = n + 1
    return shape_count


def describe(o: object) -> str:
    match o:
        case Base(n=0 | 1 as small):
            return f"small {small}"
        case Base(n=n) if n > 100:
            return "large"
        case float(x) | int(x):
            return f"num {x}"
        case str(x):
            return x
        case _:
            return type(o).__name__


def known(n: int) -> bool:
    match n:
        case 0x10 | 0b11 | 1_000:
            return True
    return False


def user(m: dict[str, dict[str, str]]) -> str:
    match m:
        case {"user": {"name": name, **extra}}:
            return f"{name} {len(extra)}"
        case {"user": _}:
            return "?"
        case _:
            return "-"


def in_pairs(xs: list[int]) -> Iterator[str]:
    while xs:
        match xs:
            case [a, b, *xs]:
                yield f"{a}+{b}"
            case [a]:
                yield f"{a}"
                xs = []


def guards(x: int) -> str:
    match x:
        case y if y == LIMIT:
            return "limit"
        case _ if (z := x + 1) > 5:
            return f"z{z}"
        case _:
            return "none"


def rebound(b: Base) -> int:
    match b.n:
        case 1:
            return b.n
        case n if n > b.n - 1:
            b = Base(n + 1)
            return b.n
        case _:
            return 0


class Counter:
    count: int
    last: str | None

    def __init__(self) -> None:
        self.count = 0
        self.last = None

    def feed(self, s: str | None) -> None:
        match s, self.last:
            case None, None:
                self.count -= 1
            case str(a), None:
                self.last = a
            case str(a), str(b) if a == b:
                self.count += 1
            case (new, _):
                self.last = new


def real(f: float) -> str:
    match f:
        case -0.0:
            return "z"
        case 1e3:
            return "k"
        case float(v):
            return str(v)


@dataclass
class Acc:
    n: int
    next: Acc | None = None

    def add(self, k: int) -> int:
        self.n += k
        return self.n


def method_of(o: object) -> Callable[[int], int] | None:
    match o:
        case Acc(add=f):
            return f
        case _:
            return None


def method_of_known(a: Acc | None) -> Callable[[int], int] | None:
    match a:
        case Acc(next=Acc(add=f)):
            return f
        case Acc() as c:
            return c.add
        case None:
            return None


def method_of_field(a: Acc) -> Callable[[int], int]:
    match a:
        case Acc(next=Acc() as inner):
            return inner.add
        case Acc(add=f):
            return f


def test_bound_methods() -> None:
    f = method_of(Acc(1))
    assert f is not None and f(2) == 3 and f(2) == 5
    assert method_of("x") is None and method_of_known(None) is None
    g = method_of_known(Acc(1, Acc(10)))
    h = method_of_known(Acc(1))
    assert g is not None and h is not None
    assert [g(1), g(1), h(1), h(1)] == [11, 12, 2, 3]
    assert method_of_field(Acc(1, Acc(20)))(1) == 21 and method_of_field(Acc(5))(1) == 6


def test_subjects() -> None:
    assert [pair(None, True), pair(None, False), pair(Sub(4), True), pair(Base(5), False), pair(Base(5), True)] == [
        "none true", "rest", "sub 4", "base 5", "rest"]
    assert [nested(K.A, Lv.X), nested(K.A, Lv.Y), nested(K.B, Lv.X)] == [1, 2, 3]
    assert [count_up(), count_up()] == [5, 6]
    assert [rebound(Base(1)), rebound(Base(7))] == [1, 8]
    c = Counter()
    for s in ["a", "a", None, None, "b", "b", "b"]:
        c.feed(s)
    assert c.count == 2 and c.last == "b"


def test_sequences() -> None:
    assert [own_sequence(Seq(n)) for n in [0, 1, 2, 4]] == ["empty", "one 0", "0 [] 10", "0 [10, 20] 30"]
    assert [packed(array("i", [1, 2, 9])), packed(array("i", [1])), packed(array("i", []))] == [9, -1, -1]
    assert last_of([1], 0) == 1 and last_of([1, 2, 3], 0) == 3 and last_of(["a", "b"], "z") == "b"
    none: list[str] = []
    assert last_of(none, "d") == "d"
    assert tally([("add", 5), ("sub", 2), ("abc", 1)]) == 1006 and tally([("q", 9)]) == 0
    assert list(in_pairs([1, 2, 3, 4, 5])) == ["1+2", "3+4", "5"]


def test_values() -> None:
    assert [describe(Base(1)), describe(Sub(200)), describe(2.5), describe("s"), describe(Base(7))] == [
        "small 1", "large", "num 2.5", "s", "Base"]
    assert [known(n) for n in [16, 3, 1000, 4]] == [True, True, True, False]
    assert [user({"user": {"name": "x", "k": "v"}}), user({"user": {}}), user({})] == ["x 1", "?", "-"]
    assert [guards(3), guards(9), guards(0)] == ["limit", "z10", "none"]
    assert [real(0.0), real(1000.0), real(2.0)] == ["z", "k", "2.0"]


class Suit(Enum):
    A = 1
    B = 2


@dataclass
class N:
    x: int


@value_type
@dataclass(frozen=True)
class P:
    x: int
    n: N | None


@value_type
@dataclass(frozen=True)
class Q:
    p: P
    name: str


def boxed(o: object) -> str:
    match o:
        case P(x, N(y)):
            return f"P{x} {y}"
        case P(x=3) as p:
            return f"P3 {p.x}"
        case Q(p=P(x=1, n=None), name=s):
            return f"Q {s}"
        case Q(name=s) as q:
            return f"q {s} {q.p.x}"
        case Suit() as k:
            return k.name
        case bool(b):
            return f"b{b}"
        case int(i):
            return f"i{i}"
        case float(f):
            return f"f{f}"
        case _:
            return "?"


def rebound_value(p: P) -> int:
    match p:
        case P(x=x, n=N(y)) as old:
            p = P(x + 1, None)
            return x + y + old.x + p.x
        case P(x):
            p = P(9, None)
            return x + p.x


def nested_value(q: Q | None) -> str:
    match q:
        case Q(P(x, None), s) if x > 0:
            return f"{x}{s}"
        case Q(P(n=N(x=v)), _):
            return f"n{v}"
        case Q():
            return "q"
        case None:
            return "none"


def assigned() -> str:
    v: P | None = P(4, None)
    out = ""
    match v:
        case None:
            out += "none"
        case P(x):
            out += str(x)
    n: int | None = None
    match n:
        case None:
            out += "none"
        case 3:
            out += "3"
        case _:
            out += "?"
    return out


def test_value_types() -> None:
    assert [boxed(P(1, N(2))), boxed(P(3, None)), boxed(P(8, None)), boxed(Q(P(1, None), "a")), boxed(Q(P(2, None), "b"))] == [
        "P1 2", "P3 3", "?", "Q a", "q b 2"]
    assert [boxed(Suit.B), boxed(True), boxed(4), boxed(2.5), boxed("s")] == ["B", "bTrue", "i4", "f2.5", "?"]
    assert [rebound_value(P(1, N(5))), rebound_value(P(2, None))] == [9, 11]
    assert [nested_value(Q(P(1, None), "z")), nested_value(Q(P(0, N(6)), "z")), nested_value(Q(P(0, None), "")),
            nested_value(None)] == ["1z", "n6", "q", "none"]
    # What the variable was given does not make a pattern of its declared type a mistake.
    assert assigned() == "4none"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bound_methods, test_bound_methods.__name__)
    registry.add_test_method(test_subjects, test_subjects.__name__)
    registry.add_test_method(test_sequences, test_sequences.__name__)
    registry.add_test_method(test_value_types, test_value_types.__name__)
    registry.add_test_method(test_values, test_values.__name__)
