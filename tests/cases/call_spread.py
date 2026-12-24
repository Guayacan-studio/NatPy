# natpy-test: kind=case expect=run
# summary: a '*src' argument: printed item by item, collected into '*args' from any iterable, and passed as separate
#   arguments when it is a fixed tuple
# exercises: 03-semantics/functions-and-calls.md

from __future__ import annotations

from collections.abc import Iterator, Iterable
from dataclasses import dataclass

from test_registry import ITestRegistry


@dataclass
class Pt:
    x: int
    y: int


class Shape:
    dims: tuple[int, int]

    def __init__(self, w: int, h: int, *rest: int) -> None:
        self.dims = (w, h)
        self.rest = list(rest)

    rest: list[int]

    def area(self, a: int, b: int) -> int:
        return a * b

    def show(self) -> None:
        print(self.area(*self.dims), *self.dims)


class A:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class B(A):
    pass


def show(*args: object) -> None:
    print(len(args), list(args))


def ints(*args: int) -> int:
    return sum(args)


def floats(*args: float) -> float:
    return sum(args)


def total(*args: A) -> int:
    return sum([a.n for a in args])


def three(a: int, b: str, c: float) -> str:
    return f"{a}{b}{c}"


def pairs(n: int) -> Iterator[tuple[int, str]]:
    for i in range(n):
        print("made", i)
        yield i, str(i)


def mk() -> tuple[int, int]:
    print("mk")
    return (7, 8)


def first[T](*xs: T) -> T:
    return xs[0]


def spread_all(t: tuple[int, str, float]) -> None:
    print(three(*t))
    print(three(1, *("b", 2.5)))
    show(*t, *t)
    del t


def main2(seq: Iterable[int]) -> None:
    print(*seq, sep="+")
    show(*seq)


def test_call_spread() -> None:
    t = ("it", 2)
    show(*t)
    show("a", *t, None is None)
    show(*mk())
    show(*mk(), *[1, 2], *"ab", *range(2))
    xs = [1, 2, 3]
    q = mk2()
    show(*xs)
    print(ints(*xs), ints(*(1, 2)), ints(*mk()), floats(*[0.5, 1.5]), floats(1.5, *(2.5, 3.25)))
    print(total(*[B(1), B(2)], A(3)), total(*(B(4), A(5))))
    spread_all((1, "x", 0.5))
    print(Pt(*(1, 2)), Pt(*q))
    print(max(*xs), min(*xs))
    s = Shape(*(3, 4), *xs)
    s.show()
    print(s.rest, max(*(3, 9)), min(*t2()))
    print(*pairs(2), "end", sep=";")
    print(*mk(), end="!\n")
    print(*{1: 2}, *{3}, *(), *[], *b"ab", *(True, None, 1.5))
    print(*[[1], [2]], *[True, False], *["q", "r"])
    main2(xs)
    print(first(*xs), first(*("a", "b")))
    f = lambda a, b: a + b
    g = add
    print(g(*(1, 2)))
    print("%s-%s" % (*t,), "{}/{}".format(*t))
    print(*t[:1])


def add(a: int, b: int) -> int:
    return a + b


def t2() -> tuple[int, int]:
    return (5, 4)


def mk2() -> tuple[int, int]:
    return (5, 4)


def noisy(n: int) -> int:
    print("n", n)
    return n


def order() -> None:
    t = (1, 2)
    print(three4(noisy(5), *t, noisy(6)))


def three4(a: int, b: int, c: int, d: int) -> str:
    return f"{a}{b}{c}{d}"


class Sub(Shape):
    def __init__(self, d: tuple[int, int], *r: int) -> None:
        super().__init__(*d, *r)

    def area(self, a: int, b: int) -> int:
        return super().area(*self.dims) + a + b


def test_spread_binds_like_written_arguments() -> None:
    order()
    s = Sub((2, 3), 4, 5)
    print(s.area(*s.dims), s.rest)
    fs = [add]
    h = fs[0]
    print(h(*s.dims))

    def nd(a: int, b: int = 4) -> int:
        return a * b

    print(nd(*s.dims), nd(*(5,)))


def limits(n: int) -> Iterator[int]:
    yield 1
    yield n


def range_of(f: list[int]) -> str:
    try:
        return str(range(*f))
    except TypeError as e:
        return str(e)


def slice_of(f: list[int]) -> str:
    try:
        return str(slice(*f))
    except TypeError as e:
        return str(e)


# The arguments of `range` and `slice` decide by their number what each means.
def test_spread_into_range_and_slice() -> None:
    n = [2, 5]
    t = (1, 6, 2)
    assert list(range(*n)) == [2, 3, 4] and list(range(*t)) == [1, 3, 5] and list(range(*mk2())) == []
    assert list(range(*slice(1, 3).indices(4))) == [1, 2] and list(range(*limits(4))) == [1, 2, 3]
    assert [i for i in range(*t)] == [1, 3, 5] and [i for i in range(*n) if i != 3] == [2, 4]
    total = 0
    for i in range(*n):
        total += i
    for i in range(*t):
        total += 10 * i
    for i in range(*t2()):
        total += 1000
    assert total == 99
    assert range(*n, 2) == range(2, 5, 2) and range(0, *n) == range(0, 2, 5) and len(range(*n)) == 3
    assert "abcdefgh"[slice(*n)] == "cde" and "abcdefgh"[slice(*t)] == "bdf" and slice(*mk2()) == slice(5, 4)
    bounds: list[int | None] = [None, 3]
    assert "abcdefgh"[slice(*bounds)] == "abc" and list(enumerate(range(*n))) == [(0, 2), (1, 3), (2, 4)]
    wrong: list[list[int]] = [[], [3], [1, 2, 3, 4]]
    for f in wrong:
        print(range_of(f), slice_of(f))


def test_spread_into_compiler_lowered_calls() -> None:
    t = (17, 5)
    assert divmod(*t) == (3, 2) and pow(*t) == 17 ** 5 and max(*t) == 17 and round(*(2.346, 2)) == 2.35
    assert len(*(t,)) == 2 and str(*(5,)) == "5" and abs(*(-3,)) == 3 and t.index(*(5,)) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_call_spread, test_call_spread.__name__)
    registry.add_test_method(test_spread_binds_like_written_arguments, test_spread_binds_like_written_arguments.__name__)
    registry.add_test_method(test_spread_into_range_and_slice, test_spread_into_range_and_slice.__name__)
    registry.add_test_method(test_spread_into_compiler_lowered_calls, test_spread_into_compiler_lowered_calls.__name__)
