# natpy-test: kind=case expect=run
# summary: enum members and class names as values, methods, static methods and overloads taken as functions, `or` with a call
#   that never returns, expressions run for their effect alone
# exercises: 01-type-system/value-vs-reference.md, 01-type-system/unions.md
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import Enum, IntEnum, StrEnum
from typing import NoReturn

from natpy import value_type, __noexcept__
from test_registry import ITestRegistry


class Color(Enum):
    RED = 1
    BLUE = 2


class Level(IntEnum):
    LOW = 1
    HIGH = 5


class Mode(StrEnum):
    ON = "on"
    OFF = "off"


def fail(m: str) -> NoReturn:
    raise ValueError(m)


def shown(x: int | str) -> str:
    return "<" + str(x) + ">"


def noted(x: int | str, y: int) -> None:
    log.append(f"{x}/{y}")


def joined(a: int | str, b: int | float) -> str:
    return f"{a}+{b}"


log: list[str] = []


def raw[E: IntEnum](e: E) -> int:
    return e.value + 1


def label[E: Enum](e: E) -> str:
    return e.name


def word[E: StrEnum](e: E) -> str:
    return e.value


def opt[T](x: T | None, d: T) -> T:
    if x is not None:
        return x
    return d


class Tools:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    @staticmethod
    def mix(a: int, b: str) -> str:
        return b * a

    @staticmethod
    def note(s: str) -> None:
        log.append(s)

    @classmethod
    def make(cls, n: int) -> Tools:
        return cls(n)

    def two(self, a: int, b: int) -> int:
        return self.n + a * b

    def quiet(self) -> None:
        log.append("q" + str(self.n))

    @property
    def nothing(self) -> None:
        log.append("n")

    @property
    @__noexcept__(False)
    def kind(self) -> str:
        return "tools"


class More(Tools):
    @property
    def kind(self) -> str:
        return "more " + super().kind + super().kind


def values(t: Tools) -> list[object]:
    f = Tools.mix
    g = Tools.note
    h = t.make
    k = t.two
    q = t.quiet
    s: Callable[[int], str] = shown
    s2: Callable[[str], str] = shown
    n2: Callable[[int, int], None] = noted
    j2: Callable[[str, float], str] = joined
    g("g")
    q()
    n2(1, 2)
    out: list[object] = [f(2, "a"), h(4).n, k(2, 3), s(1), s2("z"), j2("q", 1.5)]
    out += [t.nothing is None, More(1).kind, Tools.__name__, int.__name__, type(t).__name__]
    e = ValueError
    out += [e.__name__, issubclass(ValueError, Exception), issubclass(e, Exception)]
    return out


def enums(c: Color, l: Level, m: Mode, n: int) -> list[object]:
    out: list[object] = [raw(l), raw(Level.LOW), label(c), word(m), l.value, m.value, l.name, c.value, l + 1, m + "!"]
    out += [l == 5, 5 == l, l < 2, 2 < l, m == "on", "on" == m, l != Level.LOW, c == Color.RED, c is Color.BLUE, c != Color.RED]
    out += [c in Color, c not in Color, int(Level(n)), str(Mode("off")), Color(2) is c]
    k: int | None = l
    w: str | None = m
    out += [int(k), str(w), len(Color), [x.name for x in Color], [int(x) for x in Level], [str(x) for x in Mode]]
    d = {Color.RED: 1, Color.BLUE: 2}
    out += [d[c], {l: "a"}[Level.HIGH], c in d, isinstance(l, int), isinstance(m, str), isinstance(c, Color)]
    return out


def nots(n: int, x: int | None, s: str | None, xs: list[int] | None) -> list[object | None]:
    out: list[object | None] = []
    a = n or fail("n")
    b = x or fail("x")
    n or fail("n2")
    x or n or fail("never")
    c = s or "dflt"
    e = xs or [n]
    f = x and x + 1
    g = s and s + "!" or "none"
    h = not (n or x)
    out += [a, b, c, e, f, g, h, opt(x, 3), opt(None, 4), opt(s, "k")]
    1 if n else 2
    log.append("t") if n > 2 else log.append("u")
    n > 2 and log.append("and")
    n > 2 or log.append("or")
    "text"
    -n
    [k for k in range(2)]
    return out


def test_members() -> None:
    print(values(Tools(3)))
    print(enums(Color.BLUE, Level.HIGH, Mode.ON, 1))
    print(nots(2, 4, None, None), nots(3, 1, "s", [5]))
    for bad in (0, 1):
        try:
            nots(bad, None, "", [])
        except ValueError as e:
            print("raised", e)
    print(log)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_members, test_members.__name__)
