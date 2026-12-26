# natpy-test: kind=case expect=run
# summary: what a type parameter admits by its bound or constraints: an int, an IntEnum or a container as index, operand,
#   argument of a constrained function and right side of `in`; None sought in lists of objects
# exercises: 01-type-system/generics.md §3 and §6, 03-semantics/operators-dunders.md §8

from __future__ import annotations

from collections.abc import Sequence
from enum import IntEnum
from typing import Protocol

from test_registry import ITestRegistry


class L(IntEnum):
    A = 0
    B = 1


def at[E: int](xs: list[str], i: E) -> str:
    return xs[i]


def put[E: int](xs: list[str], i: E) -> None:
    xs[i] = "z"


class Table[E: L, V]:
    xs: list[V]
    def __init__(self, xs: list[V]) -> None:
        self.xs = xs
    def get(self, e: E) -> V:
        return self.xs[e]
    def neg(self, e: E) -> int:
        return -e + ~e


def total[T: int](xs: list[T]) -> int:
    return sum(xs)


def dbl[T: (int, str)](x: T) -> T:
    return x + x


def viaint[T: int](x: T) -> int:
    return dbl(x)


def one[T: int](x: T) -> int:
    return sum([x]) + sum(q for q in [x])


def reps[N: int](n: N) -> int:
    return len([0] * n) + len("a" * n)


def ch[T: int](x: T) -> str:
    return "abc"[x] + str(b"abc"[x])


def has[T: list[int]](x: T) -> bool:
    return 1 in x


def hasn[T: set[int]](x: T) -> bool:
    return 4 not in x


class Has(Protocol):
    def __contains__(self, x: int) -> bool: ...


class Own:
    def __contains__(self, x: int) -> bool:
        return x == 7


def hasp[T: Has](x: T) -> bool:
    return 7 in x


def hass[T: Sequence[int]](x: T) -> bool:
    return 7 in x


def hasd[T: dict[str, int]](x: T) -> bool:
    return "k" in x


class Abs(Protocol):
    def __abs__(self) -> float: ...


def ab[T: Abs](x: T) -> float:
    return x.__abs__()


class Scaled:
    x: float
    def __init__(self, x: float) -> None:
        self.x = x
    def __mul__(self, n: int) -> float:
        return self.x * n
    def __rmul__(self, n: int) -> str:
        return "r" + str(n)


class First(IntEnum):
    A = 1
    B = 2


class Second(IntEnum):
    X = 5


def repeats[N: int](n: N, ys: list[int]) -> None:
    xs = [0] * n
    xs.append(1)
    zs = n * ["a"]
    es = ys * n
    s = "ab" * n
    b = b"x" * n
    assert sum(xs) == 1 and len(xs) == 3 and zs == ["a", "a"] and es == [3, 3] and s == "abab" and b == b"xx"


def scale[N: int](n: N) -> float:
    return Scaled(2.5) * n


def scale2[N: (int, bool)](n: N) -> float:
    return Scaled(2.5) * n + 1.0


def rscale[N: int](n: N) -> str:
    return n * Scaled(2.0)


def unannotated[N: int](n: N) -> None:
    v = Scaled(4.5) * n
    assert v == 9.0 and n * Scaled(1.0) == "r2"


def lab[T: (First, Second)](x: T) -> T:
    return x


def lab2[U: (First, Second)](x: U) -> U:
    return lab(x)


def grid[E: First](e: E) -> list[int]:
    return [7] * e


class TakesNone:
    def __eq__(self, o: object | None) -> bool:
        return o is None

    def __hash__(self) -> int:
        return 1


def test_indexes_and_operands() -> None:
    xs = ["a", "b"]
    assert at(xs, 1) + at(xs, True) + at(xs, L.B) == "bbb"
    put(xs, 0)
    assert xs == ["z", "b"]
    t = Table[L, str](["p", "q"])
    assert t.get(L.B) == "q" and t.neg(L.B) == -3
    assert total([1, 2]) == 3 and viaint(4) == 8 and one(5) == 10 and reps(3) == 6
    assert ch(2) == "c99"


def test_operands_of_a_class() -> None:
    repeats(2, [3])
    unannotated(2)
    assert scale(3) == 7.5 and scale2(3) == 8.5 and rscale(4) == "r4" and grid(First.B) == [7, 7]
    assert lab2(First.A) == 1 and lab2(Second.X) == 5


def test_membership() -> None:
    assert has([1, 2]) and not has([3]) and not hasn({4}) and hasn({5})
    assert hasp(Own()) and hass([7]) and hasd({"k": 1})
    assert str(ab(-0.0)) == "0.0" and ab(-2.5) == 2.5


def test_sought_in_objects() -> None:
    plain: list[object] = [1, "a", 2.0, Own()]
    assert None not in plain and plain.count(None) == 0 and plain.count(1) == 1 and plain.count(2) == 1
    assert plain.index("a") == 1 and plain.count("b") == 0
    asked: list[object] = [1, TakesNone()]
    assert None in asked and asked.count(None) == 1 and asked.index(None) == 1
    some: list[object | None] = [None, "a", TakesNone()]
    assert some.count(None) == 2 and some.count("a") == 1 and some.index("a") == 1
    n: list[object] = [1, 2, 2]
    assert n[0] < n[1] and not n[1] < n[2] and n[1] <= n[2] and not n[1] <= n[0]
    assert n[1] > n[0] and not n[1] > n[2] and n[1] >= n[2] and not n[0] >= n[1]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_indexes_and_operands, test_indexes_and_operands.__name__)
    registry.add_test_method(test_membership, test_membership.__name__)
    registry.add_test_method(test_sought_in_objects, test_sought_in_objects.__name__)
    registry.add_test_method(test_operands_of_a_class, test_operands_of_a_class.__name__)
