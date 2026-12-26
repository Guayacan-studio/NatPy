# natpy-test: kind=case expect=run
# summary: defaults that depend on a type parameter: constructions, conditions, functions, classes, static methods, lambdas
#   and (), omitted at the end of a call or ahead of a later argument, by functions, methods, static and class
#   methods, __call__, constructors, overloads and super() calls, also from other generic bodies; generic static and
#   class methods as Callable values
# exercises: 03-semantics/functions-and-calls.md §2, §6, §10
from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import Enum, IntEnum
from typing import Final, overload

from natpy import value_type
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


LIMIT: Final[int] = 3


class E(Enum):
    A = 1
    B = 2


class L(IntEnum):
    LO = 1


@value_type
@dataclass
class Sized[T]:
    n: int
    m: int = 0


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


def same[T](x: T) -> T:
    return x


def f1[T](a: T, f: Callable[[T], T] = same, z: int = 1) -> str:
    return f"{f(a)} {z}"


def f2[T](a: T, g: Callable[[T], Box[T]] = Box, z: int = 1) -> str:
    return f"{g(a).v} {z}"


def f3[T](a: T, h: Callable[[T], None] = print, z: int = 1) -> str:
    h(a)
    return f"{z}"


def f4[T](y: T, x: Sized[T] = Sized(+1), z: int = 0) -> str:
    return f"{x.n} {x.m} {z}"


def f5[T](y: T, x: Sized[T] = Sized(-LIMIT, LIMIT * 2), z: int = 0) -> str:
    return f"{x.n} {x.m} {z}"


def f6[T](y: T, x: Sized[T] = Sized(1) if LIMIT > 5 else Sized(2), z: int = 0) -> str:
    return f"{x.n} {z}"


def f7[T](a: T, b: Callable[[T], T] = lambda x: x, c: int = 1, *d: int) -> str:
    return f"{b(a)} {c} {len(d)}"


def count[T](x: T, xs: Iterable[T] | None = (), n: int = 3) -> int:
    return (-1 if xs is None else len(list(xs))) + n


def by_enum[T: E](a: T, p: T = E.A, z: int = 0) -> str:
    return f"{p} {z}"


def opt[T](a: T, b: T | None = None, z: int = 0) -> str:
    return f"{a} {b} {z}"


def nested[T](a: T, z: int = 5) -> str:
    return f1(a, z=z) + f4(a, z=z) + str(count(a, n=z)) + G(a).m(z=z)


class Bag[T]:
    n: int

    def __init__(self, items: Iterable[T] | None = (), *, strict: bool = False) -> None:
        self.n = -1 if items is None else len(list(items)) + strict


class G[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def m(self, s: Sized[T] = Sized(4), f: Callable[[T], T] = same, z: int = 0) -> str:
        return f"{f(self.v)} {s.n} {z}"

    def u[U](self, a: U, f: Callable[[T], T] = same, g: Callable[[U], U] = same, z: int = 0) -> str:
        return f"{f(self.v)} {g(a)} {z}"

    def n(self, k: int = Sized[T](6).n, z: int = 0) -> str:
        return f"{k} {z}"

    @staticmethod
    def st(a: int, s: Sized[T] = Sized(8), z: int = 0) -> str:
        return f"{a} {s.n} {z}"

    @classmethod
    def cm(cls, a: int, s: Sized[T] = Sized(9), z: int = 0) -> str:
        return f"{a} {s.n} {z}"

    def __call__(self, a: int, s: Sized[T] = Sized(11), z: int = 0) -> str:
        return f"{a} {s.n} {z}"


def clash[U](g: G[U], u: U) -> str:
    return g.u(1.5, z=3) + g.u(u, z=4) + G[U].cm(2, z=5) + g(1, z=6) + g.st(2, z=7)


def clash2[T](g: G[list[T]], u: T) -> str:
    return g.u([u], z=3) + g.u(u, z=4) + G[T].cm(2, z=5) + g(1, z=6) + g.cm(2, z=7)


class H[W](G[W]):
    def go(self) -> str:
        return self.m(z=7) + super().m(z=8) + self.u("w", z=1)


class I(G[str]):
    def m(self, s: Sized[str] = Sized(4), f: Callable[[str], str] = same, z: int = 0) -> str:
        return "I" + super().m(z=z)


def kw[T](a: T, *, s: Sized[T] = Sized(3), z: int = 0) -> str:
    return f"{a} {s.n} {z}"


def star[T](a: T, s: Sized[T] = Sized(3), *r: int) -> str:
    return f"{a} {s.n} {list(r)}"


class Two[T]:
    def m(self, a: int | str, s: Sized[T] = Sized(3), z: int = 0) -> str:
        return f"{a} {s.n} {z}"


class Arms[T]:
    def m(self, s: int | Sized[T] = LIMIT, z: int = 0) -> str:
        return f"{s if isinstance(s, int) else s.n} {z}"

    def k(self, s: Sized[T] | int = LIMIT * 2, z: int = 0) -> str:
        return f"{s if isinstance(s, int) else s.n} {z}"


@value_type
@dataclass
class Duo[P, Q]:
    a: P | None
    b: Q | None
    n: int = 0


def duo[P, Q](p: P, q: Q, d: Duo[P, Q] = Duo(None, None, 6), z: int = 0) -> str:
    return f"{p} {q} {d.n} {z}"


def test_skipped_defaults() -> None:
    u: Arms[int] = Arms()
    assert show(u.m(), u.m(z=1), u.m(Sized(4)), u.m(5), u.k(), u.k(z=1), u.k(Sized(4))) == (
        "3 0 3 1 4 0 5 0 6 0 6 1 4 0"
    )
    assert show(f1(1), f1("a", z=2), f2(1), f2("a", z=2), f3(1), f3("a", z=2)) == ("1 1 a 2 1 1 a 2 1 2")
    assert show(f4(1), f4(1, z=2), f5(1), f5("s", z=2), f6(1), f6(1.5, z=2), f7(1), f7("a", c=2)) == (
        "1 0 0 1 0 2 -3 6 0 -3 6 2 2 0 2 2 1 1 0 a 2 0"
    )
    assert show(count(1), count(1, n=4), count("x", None, 5), Bag[int](strict=True).n, Bag[int]().n) == ("3 4 4 1 0")
    assert show(by_enum(E.B), by_enum(E.B, z=1), opt(1), opt("a", z=1), nested(1), nested("q", 6)) == (
        "E.A 0 E.A 1 1 None 0 a None 1 1 51 0 551 4 5 q 61 0 66q 4 6"
    )
    g = G(1)
    assert show(
        g.m(), g.m(z=1), g.u("a"), g.u("a", z=2), g.n(), g.n(z=3), G[int].st(1), G[str].st(1, z=2), G[int].cm(1, z=3)
    ) == ("1 4 0 1 4 1 1 a 0 1 a 2 6 0 6 3 1 8 0 1 8 2 1 9 3")
    assert show(
        H("h").go(),
        H(2.5).go(),
        I("i").m(),
        I("i").m(z=4),
        kw(1),
        kw("a", z=1),
        star(1),
        star(1, Sized(4), 5),
        Two[int]().m(1),
        Two[int]().m("a", z=2),
    ) == ("h 4 7h 4 8h w 1 2.5 4 72.5 4 82.5 w 1 Ii 4 0 Ii 4 4 1 3 0 a 3 1 1 3 [] 1 4 [5] 1 3 0 a 3 2")
    assert show(clash(g, 5), clash2(G([1.5]), 2.5)) == (
        "1 1.5 31 5 42 9 51 11 62 8 7 [1.5] [2.5] 3[1.5] 2.5 42 9 51 11 62 9 7"
    )
    assert show(duo(1, "a"), duo("b", 2.5, z=3), duo(1, 2, Duo(1, 2), 4)) == ("1 a 6 0 b 2.5 6 3 1 2 0 4")
    gs: G[str] = I("up")
    assert show(gs.m(z=1), gs.m()) == ("Iup 4 1 Iup 4 0")


class Statics:
    @staticmethod
    def st[T](x: T) -> T:
        return x

    @staticmethod
    def cnt[T](x: T) -> int:
        return 7


def id_default[T](a: T, g: Callable[[T], T] = Statics.st) -> T:
    return g(a)


def cnt_default[T](a: T, g: Callable[[T], int] = Statics.cnt, z: int = 0) -> int:
    return g(a) + z


class Applied[T]:
    v: T

    def __init__(self, v: T, f: Callable[[T], T] = Statics.st, *, z: int = 0) -> None:
        self.v = f(v)


class AppliedInt(Applied[int]):
    def __init__(self) -> None:
        super().__init__(4, z=1)


def test_static_defaults() -> None:
    assert show(
        id_default(1), id_default("a"), cnt_default(1), cnt_default("b", z=3), AppliedInt().v, Applied("a", z=3).v
    ) == ("1 a 7 10 4 a")


class Values:
    @staticmethod
    def st[T](x: T) -> T:
        return x

    @staticmethod
    def cnt[T](x: T) -> int:
        return 7

    @classmethod
    def cm[T](cls, x: T) -> T:
        return x

    @staticmethod
    def plain(x: int) -> int:
        return x + 1


class ValuesOf[U]:
    @staticmethod
    def two[T](x: T) -> list[T]:
        return [x]


def take(f: Callable[[int], int]) -> int:
    return f(3)


def test_static_values() -> None:
    a: Callable[[int], int] = Values.st
    b: Callable[[str], str] = Values.st
    c: Callable[[str], int] = Values.cnt
    d: Callable[[int], int] = Values.cm
    fs: list[Callable[[int], int]] = [Values.plain]
    assert show(a(1), b("q"), c("z"), d(4), [f(5) for f in fs], take(Values.st), take(Values.cnt), take(Values.cm)) == (
        "1 q 7 4 [6] 3 7 3"
    )


@value_type
class CountOf[T]:
    n: int

    def __init__(self, *xs: int) -> None:
        self.n = len(xs)


@value_type
class BaseOf[T]:
    b: int

    def __init__(self, b: int) -> None:
        self.b = b


@value_type
class Ten[T](BaseOf[T]):
    def __init__(self, b: int, c: int = 10) -> None:
        super().__init__(b * c)


@value_type
class Either[T]:
    n: int
    s: str

    def __init__(self, x: int | str, o: object = 3) -> None:
        self.n = x if isinstance(x, int) else len(x)
        self.s = f"{o}"


class Skips[T]:
    def count(self, p: CountOf[T] = CountOf(1, 2, 3), q: CountOf[T] = CountOf(), z: int = 0) -> str:
        return f"{p.n} {q.n} {z}"

    def sub(self, p: BaseOf[T] = Ten(2), q: BaseOf[T] = Ten(2, 6), z: int = 0) -> str:
        return f"{p.b} {q.b} {z}"

    def either(self, p: Either[T] = Either("abc", 4), q: Either[T] = Either(5), z: int = 0) -> str:
        return f"{p.n} {p.s} {q.n} {q.s} {z}"


def test_skipped_constructions() -> None:
    g: Skips[int] = Skips()
    assert show(g.count(), g.count(z=1), g.sub(), g.sub(z=1), g.either(), g.either(z=1)) == (
        "3 0 0 3 0 1 20 12 0 20 12 1 3 4 5 3 0 3 4 5 3 1"
    )


def one(x: object) -> int:
    return 1


class Stubs[T]:
    @overload
    def m(self, a: int, f: Callable[[T], int] = ..., z: int = ...) -> str: ...
    @overload
    def m(self, a: str, f: Callable[[T], int] = ..., z: int = ...) -> str: ...
    @overload
    def m(self, a: bytes, f: Callable[[T], int], z: int = ...) -> str: ...
    def m(self, a: object, f: Callable[[T], int] = one, z: int = 0) -> str:
        return f"{a} {z}"


def test_stub_defaults() -> None:
    s: Stubs[int] = Stubs()
    assert show(s.m(1), s.m("a"), s.m(1, z=2), s.m("a", z=2), s.m(b"x", one)) == ("1 0 a 0 1 2 a 2 b'x' 0")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_skipped_defaults, test_skipped_defaults.__name__)
    registry.add_test_method(test_static_defaults, test_static_defaults.__name__)
    registry.add_test_method(test_static_values, test_static_values.__name__)
    registry.add_test_method(test_skipped_constructions, test_skipped_constructions.__name__)
    registry.add_test_method(test_stub_defaults, test_stub_defaults.__name__)
