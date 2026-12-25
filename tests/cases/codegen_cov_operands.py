# natpy-test: kind=case expect=run
# summary: operators of value types and classes with the receiver on either side, numbers of mixed kinds compared, combined
#   and tested for membership, displays with unpacking, `%` and `format`
# exercises: 03-semantics/operators-dunders.md, 02-runtime-library/tuple.md, 02-runtime-library/strings.md
from __future__ import annotations

from collections.abc import Callable, Iterator, Set
from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


def count(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def nada() -> None:
    log.append("nada")


log: list[str] = []


@value_type
@dataclass
class Money:
    c: int

    def __radd__(self, o: int) -> Money:
        return Money(o + self.c)

    def __add__(self, o: Money) -> Money:
        return Money(self.c + o.c)

    def __sub__(self, o: int) -> Money:
        return Money(self.c - o)

    def __rsub__(self, o: int) -> Money:
        return Money(o - self.c)

    def __getitem__(self, i: int) -> int:
        return self.c * i

    def both(self, o: Money) -> str:
        a = 5 + self
        b = self + o
        c = o + self
        d = 9 - self
        return f"{a.c} {b.c} {c.c} {d.c} {self[2]} {self == o} {o == self} {(self - 1).c}"

    def closures(self) -> list[int]:
        f: Callable[[], int] = lambda: self.c + self[1]
        g = [self.c + k for k in range(2)]
        return [f()] + g + sorted([3, 1], key=lambda q: q * self.c)


class Num:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def __eq__(self, o: object) -> bool:
        return isinstance(o, Num) and o.v == self.v

    def __hash__(self) -> int:
        return self.v

    def __lt__(self, o: Num) -> bool:
        return self.v < o.v

    def __ge__(self, o: Num) -> bool:
        return self.v >= o.v

    def __add__(self, o: int) -> Num:
        return Num(self.v + o)

    def __radd__(self, o: int) -> Num:
        return Num(o * 100 + self.v)

    def __mod__(self, o: int) -> int:
        return self.v % o

    def __invert__(self) -> int:
        return ~self.v

    def __pos__(self) -> Num:
        return self

    def __neg__(self) -> Num:
        return Num(-self.v)

    def rel(self, o: Num, p: Num | None) -> list[object]:
        return [self < o, o < self, self >= o, self > o, self == o, o == self, self != o, self == p, p == self, self is o,
                (1 + self).v, (self + 1).v, self % 2, ~self, (+self).v, (-self).v, self in [o, self], o in (self, o)]


def numbers(n: int, f: float, b: bool, c: bool, big: int) -> list[object]:
    out: list[object] = [n < f, f < n, n <= f, n >= f, n == f, n != f, f == n, b == n, n == b, b < n, b == True, b != c, b & c, b | c, b ^ c]
    out += [b + c, -b, +b, ~n, -(-5), - -n, -(n if b else 3), +n, not n, big < f, big >= f, n < big, b is c, b is not None]
    out += [n in (1, 2, 3), n in (1, 2.5), n in [1, 9223372036854775807], f in (1, 2), n not in {1, 5}, b in (True,), n in (), n not in []]
    out += [n in range(5), n not in range(2, 9, 2), "a" in "abc", "z" not in "abc", n in {1: 2}, n in set([2]), n in frozenset([3])]
    out += [1 < n < 5, 1 < n <= 2 < big, n == n == 3, f < n < big, 0 <= n != 4 > 1]
    out += [n ** 2, 2 ** n, n ** 0.5, f ** 2, n // 2, -n // 2, n % -2, f // 1, f % 1, n / 2, n << 2, n >> 1, n & 6, n | 8, n ^ 1]
    return out


def shapes(t: tuple[int, str, float], u: tuple[int, ...], v: tuple[int | None, int], i: int, xs: list[int], g: Iterator[int]) -> list[object]:
    a: tuple[int | None, str | None] = (None, None)
    b: tuple[object | None, int] = (nada(), 1)
    c = (*xs, 1, *u)
    d = (*t, 4)
    e = [*xs, *u, *"ab"]
    f = {*xs, 9}
    h = {**{"a": 1}, "b": 2}
    out: list[object] = [a, b, c, d, len(e), sorted(f), sorted(h.items()), t[0], t[-1], t[1:], t[:2], t[::2], t[i], v[i] is None, u[i], u[1:], u[-1]]
    out += [t == (1, "b", 2.5), t != t, u == (1, 2), (1, 2) == u, t < (2, "a", 0.0), len(t), len(u), 1 in u, "b" in t]
    out += [x for x in t]
    out += [str(x) for x in v]
    for q in v:
        out.append(q is None)
    out += [bool(g), "g" if g else "h", not g, next(g), list(g), max(xs), min(1, i), max(1.5, i), sum(xs, 5), abs(-i)]
    return out


def texts(a: int, b: str, t: tuple[int, str], u: object, r: Num) -> list[str]:
    return ["%d-%s" % (a, b), "%s" % a, "%s|%s" % t, "%5.2f%%" % 1.5, "%r" % b, "%s" % (u,), "%x %o %e" % (a, a, 1.5), "%(k)s" % {"k": 1},
            f"{a:>4}|{b!r:<5}|{a:{a}d}|{1.5:.{a}f}|{u}|{b:^7}", "{} {}".format(a, b), "{0}{1!r}{0:03d}".format(a, b), "{x.v}".format(x=r),
            f"{a=}", f"{b!s}{{}}", b"%d %s".decode(), str(b"x"), repr(b), "a" "b", b * 2, 2 * b, b + b[0] + b[-1:]]


def sets(a: set[int], b: frozenset[int], c: Set[int], o: object) -> list[object]:
    out: list[object] = [sorted(a | {1}), sorted(b & a), sorted(a - b), sorted(a ^ b), a <= {1, 2, 3}, a < a, a == b, 1 in c, 9 not in c]
    out += [isinstance(a, frozenset), isinstance(b, frozenset), isinstance(b, set), isinstance(o, (int, str))]
    return out


def test_operands() -> None:
    print(Money(3).both(Money(4)), Money(2).closures())
    print(Num(3).rel(Num(4), None), Num(5).rel(Num(5), Num(5)))
    print(numbers(3, 2.5, True, False, 10 ** 15), numbers(1, 1.0, False, True, -(10 ** 15)))
    print(shapes((1, "b", 2.5), (1, 2), (None, 5), 1, [3, 1], count(3)))
    print(texts(3, "ab", (1, "q"), 7, Num(8)))
    print(sets({1, 2}, frozenset([2, 3]), {1}, "s"))
    print(log)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_operands, test_operands.__name__)
