# natpy-test: kind=case expect=run
# summary: the `repr()` of an IntEnum/StrEnum member through `!r`, `%r`, a dataclass field and a nullable name, and
#   members joined with plain numbers and strings
# exercises: 01-type-system/value-vs-reference.md §7

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum

from test_registry import ITestRegistry


@dataclass
class Early:
    p: P | None
    s: S


class P(IntEnum):
    LOW = 1
    HIGH = 2


class Other(IntEnum):
    X = 5


class S(StrEnum):
    A = "a"


class T(StrEnum):
    B = "b"


@dataclass(frozen=True)
class Late:
    p: P
    q: S | None = None


def test_conversions() -> None:
    p = P.LOW
    s = S.A
    assert f"{p!r} {s!r}" == "<P.LOW: 1> <S.A: 'a'>"
    assert f"{p!a} {p} {p:>4} {s!r:>12} {p!s}" == "<P.LOW: 1> 1    1   <S.A: 'a'> 1"
    assert "{!r}".format(p) == "<P.LOW: 1>"
    assert "{0!r} {0}".format(s) == "<S.A: 'a'> a"
    assert "%r" % p == "<P.LOW: 1>"
    assert "%r %s %d" % (p, p, p) == "<P.LOW: 1> 1 1"
    fmt = "%r|%s"
    assert fmt % (p, s) == "<P.LOW: 1>|a"


def test_nullable_members() -> None:
    n: P | None = None
    m: P | None = P.HIGH
    k: S | None = S.A
    assert repr(n) == "None"
    assert repr(m) == "<P.HIGH: 2>"
    assert f"{n!r} {m!r} {k!r}" == "None <P.HIGH: 2> <S.A: 'a'>"
    assert "%r %r" % (n, k) == "None <S.A: 'a'>"


def test_dataclass_fields() -> None:
    assert repr(Late(P.LOW)) == "Late(p=<P.LOW: 1>, q=None)"
    assert repr(Late(P.HIGH, S.A)) == "Late(p=<P.HIGH: 2>, q=<S.A: 'a'>)"
    assert repr(Early(None, S.A)) == "Early(p=None, s=<S.A: 'a'>)"


def double(n: int) -> int:
    return n * 2


def lower(p: P, right: bool) -> int:
    return p - 1 if right else p


def test_joins_with_numbers() -> None:
    p = P.HIGH
    yes = len("a") == 1
    assert double(p - 1 if yes else p) == 2
    assert lower(p, False) == 2
    x = p if yes else 3
    assert x + 1 == 3
    w = P.LOW if yes else Other.X
    assert w + 1 == 2
    z = P.LOW if yes else P.HIGH
    assert z is P.LOW
    n: int | None = p if yes else None
    assert n == 2
    assert sum([P.LOW, 3]) == 4
    d = {"a": P.LOW, "b": 4}
    assert d["a"] + d["b"] == 5
    v = p or 3
    assert v + 1 == 3


def test_joins_with_strings() -> None:
    yes = len("a") == 1
    s = S.A if yes else "lit"
    assert s.upper() == "A"
    u = S.A if yes else T.B
    assert u + "!" == "a!"
    assert "".join(["x", S.A]) == "xa"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_conversions, test_conversions.__name__)
    registry.add_test_method(test_nullable_members, test_nullable_members.__name__)
    registry.add_test_method(test_dataclass_fields, test_dataclass_fields.__name__)
    registry.add_test_method(test_joins_with_numbers, test_joins_with_numbers.__name__)
    registry.add_test_method(test_joins_with_strings, test_joins_with_strings.__name__)
