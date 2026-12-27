# natpy-test: kind=case expect=run
# summary: stores, calls and tests through receivers known by a bound only (a class, a protocol, IntEnum, a runtime
#   exception) or held in deferred storage; slice stores between containers of different items; isinstance of
#   tuples of classes; a generator held as an iterator of a base; chains and conditions whose tests build
#   something first
# exercises: 01-type-system/generics.md, 01-type-system/runtime-type-info.md, 04-compiler-internals/store-effects.md
from __future__ import annotations

import copy
from array import array
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from enum import Enum, IntEnum, StrEnum
from typing import Protocol, cast
from natpy import value_type
from test_registry import ITestRegistry
LOG: list[str] = []


class B:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def g[T](self, x: T) -> T:
        return x


class D(B):
    def g[T](self, x: T) -> T:
        return x


class HasX(Protocol):
    x: int


class HasP(Protocol):
    @property
    def p(self) -> int: ...


class X:
    x: int
    xs: list[int]

    def __init__(self) -> None:
        self.x = 1
        self.xs = [1, 2]

    @property
    def p(self) -> int:
        return self.x


class Color(Enum):
    RED = 1


class Lv(IntEnum):
    LO = 1
    HI = 2


class S(StrEnum):
    A = "a"


def bump_x[T: HasX](t: T) -> int:
    t.x = 3
    t.x += 1
    return t.x


def bump_b[T: X](t: T) -> int:
    t.x = 5
    t.x += 2
    t.xs[0] += 4
    return t.x + t.xs[0]


class Holder[T: X]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item

    def bump(self) -> int:
        self.item.xs[1] += 3
        self.item.x += 1
        return self.item.xs[1] + self.item.x

    @staticmethod
    def st[U](u: U) -> U:
        return u

    def use(self) -> int:
        return Holder[T].st(3)


def generic_recv[T: B](t: T) -> int:
    return t.g(3)


def enum_of[E: IntEnum](e: E) -> list[bool]:
    return [isinstance(e, int), isinstance(e, str), e == 1]


def str_enum(e: StrEnum, i: IntEnum) -> list[bool]:
    return [isinstance(e, str), isinstance(e, int), isinstance(i, int)]


def errs[T: ValueError](e: T) -> str:
    return str(e.args)


def slices() -> list[object]:
    fs = [1.5, 2.5, 3.5]
    xs = [7, 8, 9]
    ba = bytearray(b"abcd")
    fs[0:2] = xs[0:2]
    ba[0:2] = xs[1:3]
    a = array("i", [1, 2, 3])
    b = array("i", [4, 5, 6])
    a[0:2] = b[1:3]
    a[0:1] = array("i", [9])[0:1]
    return [fs[2], bytes(ba), a.tolist()]


def seqs(s: Sequence[int], xs: list[int] | None, o: object, st: set[int]) -> list[object]:
    a, b = s
    c, *d = s
    return [a, b, c, d, isinstance(xs, (dict, list)), isinstance(xs, (set, list)), isinstance(st, (dict, frozenset)), isinstance(st, frozenset), isinstance(xs, (dict, set))]


def frozen() -> list[object]:
    f = frozenset([1])
    w, w = 1, 2
    x: int = 1
    x: int
    return [len(f), w, x]


def chains(n: int) -> list[object]:
    a: float
    b: object
    c: object
    a = b = c = n
    return [a == n, b, c]


def gens() -> Iterator[D]:
    yield D(3)


class It:
    it: Iterator[B]

    def __init__(self) -> None:
        self.it = gens()


class Steps:
    def __iter__(self) -> Iterator[int]:
        yield 1
        yield 2


def steps() -> float:
    q: float = 0.5
    t = 0.0
    for q in Steps():
        t += q
    return t + q


@value_type
class Bag:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __getitem__(self, i: int) -> int:
        LOG.append(f"get{self.n}{i}")
        return i

    def __delitem__(self, i: int) -> None:
        LOG.append(f"del{i}")

    def keyed(self, xs: list[int]) -> list[int]:
        return sorted(xs, key=self.weigh)

    def weigh(self, k: int) -> int:
        return -k * self.n

    def add_to(self, a: Acc) -> int:
        a += self
        return a.t

    def each(self, k: int) -> Iterator[int]:
        yield k + self.n


class Acc:
    t: int
    bag: Bag
    bags: list[Bag]

    def __init__(self) -> None:
        self.t = 0
        self.bag = Bag(1)
        self.bags = [Bag(2)]

    def __iadd__(self, b: Bag) -> Acc:
        self.t += b.n
        return self

    def __getitem__(self, i: int) -> Bag:
        return self.bags[i]

    @property
    def pb(self) -> Bag:
        return self.bag


def bag() -> list[object]:
    b = Bag(3)
    del b[2]
    f: Callable[[int], Iterator[int]] = b.each
    return [b[1], b.keyed([1, 2]), b.add_to(Acc()), list(f(1))]


def conv(u: tuple[D | None, int]) -> list[object]:
    b: tuple[B | None, int] = u
    return [b[0] is None]


def picks(a: int, b: int | None, c: bool, m: int | None) -> list[object]:
    if b is not None:
        return [a or b, opt(m, 3), (1 if c else 2) * 3]
    return []


def opt[T](x: T | None, y: T) -> T:
    return y if x is None else x


def late(c: bool) -> int:
    try:
        x = B(1)
        y = B(2)
    except ValueError:
        return 0
    return (x or y).n + (x if c else y).n


def is_true(b: bool | None, o: object) -> list[bool]:
    return [b is True, o is True]


def tests(xs: list[int]) -> str:
    if len(xs) > 5:
        return "a"
    elif ",".join(str(x) for x in xs) == "1":
        return "b"
    elif any(x > 3 for x in xs) and max(x for x in xs) > 3:
        return "c"
    return "d"


def voids(xs: list[int]) -> None:
    return xs.append(1) or xs.append(2)


def boxes(ys: list[int], h: X, n: int) -> int:
    try:
        d = b"abcdefgh"
    except ValueError:
        return 0
    t = 0
    for i in range(n):
        for j in range(2):
            t += ys[i * h.x + j] + ys[i + j] + d[i * 2 + j]
    return t


@value_type
@dataclass
class Own:
    n: int
    xs: list[int]

    def __init__(self, n: int) -> None:
        self.n = n
        self.xs = [n]


@dataclass(init=False)
class NoInit:
    a: int = 3


class Mix[T]:
    def add(self, x: T, xs: list[T] = []) -> int:
        xs.append(x)
        return len(xs)


class Em(Exception, Mix[int]):
    pass


class G[T]:
    pass


def test_receivers() -> None:
    assert bump_x(X()) == 4
    assert bump_b(X()) == 12
    assert Holder(X()).bump() == 7
    assert Holder(X()).use() == 3
    assert generic_recv(D(1)) == 3
    assert str(enum_of(Lv.LO)) == '[True, False, True]'
    assert str(str_enum(S.A, Lv.HI)) == '[True, False, True]'
    assert errs(ValueError("v")) == "('v',)"
    assert str(slices()) == "[3.5, b'\\x08\\tcd', [9, 6, 3]]"
    assert str(seqs([1, 2], [1], (1, 2), {1})) == '[1, 2, 1, [2], True, True, False, False, False]'
    assert str(frozen()) == '[1, 2, 1]'
    assert str(chains(4)) == '[True, 4, 4]'
    assert next(It().it).n == 3
    assert str(steps()) == '5.0'
    assert str(bag()) == '[1, [2, 1], 3, [4]]'
    assert str(LOG) == "['del2', 'get31']"
    assert str(conv((None, 2))) == '[True]'
    assert str(picks(0, 2, True, None)) == '[2, 3, 3]'
    assert str(picks(1, 2, False, 7)) == '[1, 7, 6]'
    assert late(True) == 2
    assert str(is_true(True, 2)) == '[True, False]'
    assert str(is_true(None, 3)) == '[False, False]'
    vs: list[int] = []
    voids(vs)
    assert tests([1]) == "b"
    assert tests([4]) == "c"
    assert tests([2]) == "d"
    assert tests([1, 2, 3, 4, 5, 6]) == "a"
    assert str(vs) == '[1, 2]'
    assert boxes([1, 2, 3, 4, 5, 6], X(), 2) == 410
    assert str(copy.deepcopy(Own(3)).xs) == '[3]'
    assert NoInit().a == 3
    assert Em("x").add(1) == 1
    assert G.__name__ == "G"
    assert cast(object, 3) == 3
    assert B.g(D(1), 5) == 5
    assert not isinstance(gens(), (B, int))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_receivers, test_receivers.__name__)
