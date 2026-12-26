# natpy-test: kind=case expect=run
# summary: a list of a subclass seen as a sequence of the base where a display builds it (a tuple's slot, `list(...)` of
#   an iterable, `tuple(xs)`); the class of an unannotated lambda; a dict's `keys` as a value; a string, a list or an
#   object compared with the None a call returns; `sum` of a constrained type parameter; `replace` with None
# exercises: 01-type-system/generic-variance.md, 02-runtime-library/collections.md, 03-semantics/operators-dunders.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from test_registry import ITestRegistry


class An:
    def n(self) -> str:
        return "an"


class Dg(An):
    def n(self) -> str:
        return "dg"


def dogs() -> Iterator[Dg]:
    yield Dg()
    yield Dg()


def some() -> Iterable[Dg]:
    return [Dg()]


def nullable_slot(d: list[Dg]) -> tuple[Iterable[An] | None, int]:
    return (d, 1)


def two_slots(d: list[Dg]) -> tuple[Sequence[An], Iterable[An] | None]:
    return (list(d), d)


def displays() -> str:
    m = {"a": Dg()}
    li = [Dg(), Dg()]
    xs: list[Sequence[An]] = [
        list(dogs()), list(some()), list(m.values()), list(map(lambda q: q, li)), list(filter(lambda q: True, li)),
        list(reversed(li)), tuple(li), li, li[:1], [q for q in li], sorted(li, key=lambda q: q.n())]
    k: dict[str, Sequence[An]] = {"a": list(dogs()), "b": tuple(li)}
    t: tuple[Sequence[An] | None, Sequence[An]] = (list(li), tuple(li))
    xs.append(list(li))
    return f"{[len(x) for x in xs]} {xs[0][0].n()} {len(k['a'])} {k['b'][1].n()} {len(t[1])}"


def lambda_class() -> str:
    ff = lambda x: x + 1
    gg = lambda s: type(s).__name__
    return f"{ff(1)} {type(ff).__name__} {gg(1)} {gg('a')}"


class It:
    def it(self) -> Iterator[int]:
        yield 2


def bound_generators() -> str:
    d = {"a": 1}
    f = d.keys
    g: Callable[[], Iterable[str]] = d.keys
    h: Callable[[], Iterator[int]] = It().it
    v = d.values
    return f"{list(f())} {list(g())} {list(h())} {list(v())} {bool(d.keys)} {d.keys is None} {d.keys == d.keys}"


def nothing() -> None:
    pass


def maybe(c: bool) -> str | None:
    return "a" if c else None


def against_none() -> list[bool]:
    a = An()
    xs = [1]
    out = ["a" == nothing(), nothing() == "a", "a" != nothing(), xs == nothing(), xs != nothing(), nothing() == a]
    return out + [a != nothing(), "a" == (lambda: None)(), "a" == maybe(True), maybe(False) != "a", nothing() == nothing()]


def total[T: (int, float)](xs: list[T]) -> T:
    return sum(x for x in xs)


def biggest[T: (int, float)](xs: list[T]) -> list[T]:
    return [max(x for x in xs), min([x for x in xs])]


@dataclass
class G[T]:
    a: T
    b: T | None = None


@dataclass
class P:
    x: int
    n: int | None = 1
    t: tuple[int, int] | None = (1, 2)


def replaced() -> str:
    g = G[int](1)
    s = G[str]("q")
    return f"{replace(g, a=5, b=2)} {replace(g, b=None)} {replace(s, b=None)} {replace(P(1), n=None)} {replace(P(2), t=None, x=5)}"


def test_slot_views() -> None:
    assert replaced() == "G(a=5, b=2) G(a=1, b=None) G(a='q', b=None) P(x=1, n=None, t=(1, 2)) P(x=5, n=1, t=None)"
    d = [Dg()]
    assert nullable_slot(d)[1] == 1 and nullable_slot(d)[0] is not None and len(two_slots(d)[0]) == 1
    assert displays() == "[2, 1, 1, 2, 2, 2, 2, 2, 1, 2, 2, 2] dg 2 dg 2"
    assert lambda_class() == "2 function int str"
    assert bound_generators() == "['a'] ['a'] [2] [1] True False True"
    assert against_none() == [False, False, True, False, True, False, True, False, True, True, True]
    assert total([1, 2]) == 3 and total([1.5, 2.0]) == 3.5 and biggest([1.5, 0.5]) == [1.5, 0.5]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_slot_views, test_slot_views.__name__)
