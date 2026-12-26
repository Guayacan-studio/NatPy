# natpy-test: kind=case expect=run
# summary: every way a body can raise reaches its handler: the noexcept inference may never mark such a function
#   `noexcept`, which would end the program instead. The neighbours that cannot raise are called too
# exercises: 04-compiler-internals/noexcept-inference.md
from __future__ import annotations

import builtins
import collections
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import final

from natpy import __noexcept__, value_type
from test_registry import ITestRegistry


def raises(f: Callable[[], object | None]) -> str:
    try:
        f()
    except (ValueError, KeyError) as e:
        return type(e).__name__
    except ZeroDivisionError:
        return "zero"
    except OverflowError:
        return "overflow"
    except (TypeError, Exception) as e:
        return "other " + str(e)
    return "none"


# A closure inside one member of a union parameter raises nothing; the member around it does.
def member_with_closure(x: int | str) -> str:
    f = lambda: "!"
    if isinstance(x, str):
        raise ValueError(x + f())
    return str(x) + f()


def shifted(n: int) -> int:
    return (1 << 3) + (n >> 2) + (n << n)


def shift_by_negative_literal(n: int) -> int:
    return n << -1


def floor_by_literal(n: int) -> int:
    return n // 7 + n // -7 + n // +2


def floor_by_minus_one(n: int) -> int:
    return n // -1


def floor_by_big_literal(n: int) -> int:
    return n // 9223372036854775807


def modulo_native(a: float) -> float:
    return a / 4.0 + a % 0.5


class Boom:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __bool__(self) -> bool:
        if self.n < 0:
            raise ValueError("bool")
        return self.n > 0

    def __radd__(self, other: str) -> str:
        if self.n < 0:
            raise ValueError("radd")
        return other + str(self.n)

    def __eq__(self, other: object) -> bool:
        if self.n < 0:
            raise ValueError("eq")
        return isinstance(other, Boom) and other.n == self.n

    def __hash__(self) -> int:
        if self.n < 0:
            raise ValueError("hash")
        return self.n


@final
class Sealed:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@final
class SealedHash:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __hash__(self) -> int:
        if self.n < 0:
            raise ValueError("hash")
        return self.n


# `Derived` compares and hashes the fields of `Point` too.
@value_type
@dataclass(frozen=True)
class Point:
    b: float


@value_type
@dataclass(frozen=True)
class Derived(Point):
    x: int


def if_branch(b: Boom) -> int:
    return 1 if b else 0


def comp_branch(b: Boom) -> list[int]:
    return [i for i in range(3) if b]


def add_reflected(b: Boom) -> str:
    return "a" + b


def in_set(b: Boom, s: set[Boom]) -> bool:
    return b in s


def add_to_set(b: Boom, s: set[Boom]) -> None:
    s.add(b)


def store_key(b: Boom, d: dict[Boom, int]) -> None:
    d[b] = 1


def sealed_keys(a: Sealed, b: SealedHash) -> int:
    s = {a}
    t: set[SealedHash] = set()
    t.add(b)
    return len(s) + len(t)


def derived_keys(d: Derived) -> int:
    return len({d, Derived(1.0, 2)})


def of_ints(a: int, b: bool, x: float) -> int:
    return int(a) + int(b) + int(x) + round(a) + round(x)


def ndigits(x: float) -> float:
    return round(x, 2)


class Tree:
    kids: collections.OrderedDict[str, int]

    def __init__(self) -> None:
        self.kids = collections.OrderedDict()

    def fill(self) -> int:
        self.kids["a"] = 1
        self.kids["b"] = 2
        total = 0
        for k in self.kids:
            total += self.kids[k]
        return total if "a" in self.kids else 0


# `iter` is a parameter here, and a name of no builtin.
def named_iter(iter: Callable[[int], int]) -> int:
    return next(numbers(iter(2)), 7)


def numbers(n: int) -> Iterator[int]:
    if n > 5:
        raise ValueError("numbers")
    for i in range(n):
        yield i


def first_of(xs: list[int]) -> int:
    it = builtins.iter(xs)
    return next(it, -1)


@__noexcept__
def safe_numbers(n: int) -> Iterator[int]:
    for i in range(n):
        yield i * 2


@dataclass
class Defaults:
    n: int = 3
    m: int = -4
    names: list[str] = field(default_factory=list)
    made: list[int] = field(default_factory=lambda: [1, 2])


# One base twice, over two paths.
class Named:
    def name(self) -> str:
        return "named"


class LeftNamed(Named):
    pass


class TwoArgumentSuper(Named):
    def name(self) -> str:
        return super(TwoArgumentSuper, self).name() + "!"


class RightNamed(Named):
    pass


class Both(LeftNamed, RightNamed):
    pass


def truth_of_both(b: Both | None) -> bool:
    return not b


@final
class Failure(ValueError):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__("failure " + str(code))
        self.code = code


class Slot:
    last: Failure

    def __init__(self) -> None:
        self.last = Failure(0)

    def fail(self, code: int) -> None:
        self.last = Failure(code)
        raise self.last


class Rooted(object):
    n: int

    def __init__(self) -> None:
        self.n = 1

    def __len__(self) -> int:
        return self.n


def truth_of_function(f: Rooted | None) -> str:
    if truth_of_both:
        return "function " + str(bool(f))
    return "never"


def swallow_all(n: int) -> int:
    try:
        return 10 // n
    except (ValueError, Exception):
        return -1


def swallow_base(n: int) -> int:
    try:
        return 10 // n
    except BaseException:
        return -2


def iter(xs: list[int]) -> Iterator[int]:
    if not xs:
        raise ValueError("own iter")
    return numbers(len(xs))


def own_iter(xs: list[int]) -> int:
    return next(iter(xs), -1)


def add_one[T: (int, float)](t: T) -> T:
    return 1 + t


def one_is[T: (int, float)](t: T) -> bool:
    return 1 == t


class Loud:
    def __eq__(self, other: object) -> bool:
        raise ValueError("eq")

    def __hash__(self) -> int:
        return 1


@value_type
@dataclass(frozen=True)
class LoudPoint:
    a: Loud


@value_type
@dataclass(frozen=True)
class LoudDerived(LoudPoint):
    b: int


def compare_points(a: LoudDerived, b: LoudDerived) -> bool:
    return a == b


class Mixin:
    @property
    def size(self) -> int:
        return 1


class OtherMixin:
    @property
    def size(self) -> int:
        return 2


class BothSizes(Mixin, OtherMixin):
    @property
    def size(self) -> int:
        return 3


class Explicit:
    n: int

    def __init__(self) -> None:
        self.n = 4

    @property
    @__noexcept__
    def half(self) -> int:
        return self.n // 2


class ExplicitSub(Explicit):
    @property
    @__noexcept__
    def half(self) -> int:
        return self.n // 4


class Source(ABC):
    @abstractmethod
    def items(self) -> Iterator[int]:
        yield 0


class Items(Source):
    def items(self) -> Iterator[int]:
        yield 1
        raise ValueError("items")


def total(s: Source) -> int:
    return sum(s.items())


def compared_closures(a: Callable[[], str], b: Callable[[], str]) -> bool:
    return a is b


def sizes(m: Mixin, o: OtherMixin, e: Explicit) -> int:
    return m.size * 100 + o.size * 10 + e.half


def test_dispatch() -> None:
    assert raises(lambda: own_iter([])) == "ValueError" and own_iter([1]) == 0
    assert add_one(2) == 3 and add_one(2.5) == 3.5 and one_is(1) and not one_is(2.0)
    p = LoudDerived(Loud(), 1)
    q = LoudDerived(Loud(), 1)
    assert raises(lambda: compare_points(p, q)) == "ValueError"
    assert 1
    assert "a constant is true"
    assert TwoArgumentSuper().name() == "named!"
    b = BothSizes()
    assert sizes(b, b, ExplicitSub()) == 331 and sizes(Mixin(), OtherMixin(), Explicit()) == 122
    assert raises(lambda: total(Items())) == "ValueError"
    assert compared_closures(own_name, own_name)


def own_name() -> str:
    return "own"


def test_arithmetic() -> None:
    assert shifted(2) == 16 and raises(lambda: shifted(-1)) == "ValueError"
    assert raises(lambda: shift_by_negative_literal(2)) == "ValueError"
    assert floor_by_literal(20) == 2 - 3 + 10 and floor_by_minus_one(4) == -4
    assert floor_by_big_literal(5) == 0 and modulo_native(3.25) == 0.8125 + 0.25
    assert of_ints(2, True, 3.5) == 2 + 1 + 3 + 2 + 4 and ndigits(1.236) == 1.24
    assert raises(lambda: of_ints(1, True, float("nan"))) == "ValueError"


def test_members_and_handlers() -> None:
    assert member_with_closure(1) == "1!" and raises(lambda: member_with_closure("x")) == "ValueError"
    assert swallow_all(0) == -1 and swallow_base(0) == -2 and swallow_all(5) == 2


def test_dunders() -> None:
    bad = Boom(-1)
    good = Boom(4)
    assert raises(lambda: if_branch(bad)) == "ValueError" and if_branch(good) == 1
    assert raises(lambda: comp_branch(bad)) == "ValueError" and comp_branch(good) == [0, 1, 2]
    assert raises(lambda: add_reflected(bad)) == "ValueError" and add_reflected(good) == "a4"
    # An empty container may answer without hashing (collections.md §6a).
    other: set[Boom] = {Boom(5)}
    assert raises(lambda: in_set(bad, other)) == "ValueError" and not in_set(good, other)
    assert raises(lambda: add_to_set(bad, other)) == "ValueError"
    d: dict[Boom, int] = {}
    assert raises(lambda: store_key(bad, d)) == "ValueError"
    store_key(good, d)
    assert d[Boom(4)] == 1
    assert sealed_keys(Sealed(1), SealedHash(2)) == 2
    assert raises(lambda: sealed_keys(Sealed(1), SealedHash(-2))) == "ValueError"
    assert derived_keys(Derived(1.0, 2)) == 1 and derived_keys(Derived(2.0, 2)) == 2


def test_iteration() -> None:
    assert Tree().fill() == 3
    assert named_iter(lambda n: n) == 0 and named_iter(lambda n: 0) == 7
    assert raises(lambda: named_iter(lambda n: 9)) == "ValueError"
    assert first_of([]) == -1 and first_of([4]) == 4
    assert sum(safe_numbers(4)) == 12


def test_classes() -> None:
    d = Defaults()
    assert d.n == 3 and d.m == -4 and d.names == [] and d.made == [1, 2]
    assert truth_of_both(None) and not truth_of_both(Both()) and Both().name() == "named"
    s = Slot()
    assert raises(lambda: s.fail(3)) == "other failure 3" or raises(lambda: s.fail(3)) == "Failure"
    assert s.last.code == 3
    assert truth_of_function(Rooted()) == "function True" and truth_of_function(None) == "function False"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_arithmetic, test_arithmetic.__name__)
    registry.add_test_method(test_members_and_handlers, test_members_and_handlers.__name__)
    registry.add_test_method(test_dunders, test_dunders.__name__)
    registry.add_test_method(test_iteration, test_iteration.__name__)
    registry.add_test_method(test_dispatch, test_dispatch.__name__)
    registry.add_test_method(test_classes, test_classes.__name__)
