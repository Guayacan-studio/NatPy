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


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_call_spread, test_call_spread.__name__)
    registry.add_test_method(test_spread_binds_like_written_arguments, test_spread_binds_like_written_arguments.__name__)
