# natpy-test: kind=case expect=run
# summary: a default value -- a dataclass `default_factory` lambda body, a `default=` value, a parameter default -- is typed against its own slot like a `return` value: literals, ternaries (nested too), constructor calls, comprehensions and named factories retarget to the annotated type, on plain, inherited, generic, frozen and value-type dataclasses; an empty `{}`/`set()`/`[[]]` default whose slot nests a type parameter keeps it (keyword-only too), and a call omitting a keyword-only argument never evaluates its default
# exercises: 01-type-system/dataclasses.md, 03-semantics/generic-variance.md, 03-semantics/functions-and-calls.md

from __future__ import annotations
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final
from natpy import value_type
from test_registry import ITestRegistry


DFLT__FLAG: bool = True
DFLT__OFF: bool = False
DFLT__COUNT: Final[int] = 3


class dflt__Base:
    tag: str

    def __init__(self, tag: str = "B") -> None:
        self.tag = tag


class dflt__Left(dflt__Base):
    def __init__(self) -> None:
        super().__init__("L")


class dflt__Right(dflt__Base):
    def __init__(self) -> None:
        super().__init__("R")


class dflt__Deep(dflt__Left):
    def __init__(self) -> None:
        super().__init__()
        self.tag = "D"


@value_type
@dataclass
class dflt__Point:
    x: int = 0
    y: int = 0


def dflt__make_bases() -> list[dflt__Base]:
    return [dflt__Left(), dflt__Right()]


def dflt__tags(xs: Sequence[dflt__Base]) -> str:
    out = ""
    for x in xs:
        out += x.tag
    return out


@dataclass
class dflt__Plain:
    a: list[dflt__Base] = field(default_factory=lambda: [dflt__Left()])
    b: list[dflt__Base] = field(default_factory=lambda: [dflt__Left()] if DFLT__FLAG else [])
    c: list[dflt__Base] = field(default_factory=lambda: [dflt__Right()] if DFLT__OFF else [dflt__Left(), dflt__Deep()])
    d: list[dflt__Base] = field(
        default_factory=lambda: ([dflt__Left()] if DFLT__OFF else [dflt__Right()]) if DFLT__FLAG else []
    )
    e: dict[str, list[dflt__Base]] = field(default_factory=lambda: {"l": [dflt__Left()], "r": [dflt__Right()]})
    f: set[int] = field(default_factory=lambda: {1, 2, 2})
    g: list[dflt__Base] = field(default_factory=lambda: [dflt__Left() for _ in range(DFLT__COUNT)])
    h: list[list[dflt__Base]] = field(default_factory=lambda: [[dflt__Left()], [dflt__Right(), dflt__Deep()]])
    i: dict[str, dflt__Base] = field(default_factory=lambda: {"k": dflt__Left()})
    j: list[int] = field(default_factory=lambda: [1, 2] if DFLT__FLAG else [3])
    k: list[dflt__Base] = field(default_factory=lambda: [] if DFLT__FLAG else [dflt__Left()])
    l: dflt__Base = field(default_factory=lambda: dflt__Left() if DFLT__FLAG else dflt__Deep())
    m: dflt__Point = field(default_factory=lambda: dflt__Point(1, 2))
    n: dflt__Base | None = field(default_factory=lambda: dflt__Deep() if DFLT__FLAG else None)
    o: list[dict[str, list[dflt__Base]]] = field(
        default_factory=lambda: [{"k": [dflt__Left()] if DFLT__FLAG else []}, {"z": []}]
    )


@dataclass
class dflt__Named:
    a: list[dflt__Base] = field(default_factory=list)
    b: dict[str, int] = field(default_factory=dict)
    c: set[str] = field(default_factory=set)
    d: dflt__Base = field(default_factory=dflt__Left)
    e: list[dflt__Base] = field(default_factory=dflt__make_bases)
    f: dflt__Point = field(default_factory=dflt__Point)


@dataclass
class dflt__Child(dflt__Plain):
    extra: list[dflt__Base] = field(default_factory=lambda: [dflt__Right()] if DFLT__FLAG else [])


@dataclass(frozen=True)
class dflt__Frozen:
    items: Sequence[dflt__Base] = field(default_factory=lambda: [dflt__Left()] if DFLT__FLAG else [])
    pair: tuple[dflt__Base, dflt__Base] = (dflt__Left(), dflt__Right())


@value_type
@dataclass
class dflt__ValueHolder:
    bases: list[dflt__Base] = field(default_factory=lambda: [dflt__Deep()] if DFLT__FLAG else [])
    n: int = 5


@dataclass
class dflt__Box[T]:
    items: list[T] = field(default_factory=lambda: [])
    bases: list[dflt__Base] = field(default_factory=lambda: [dflt__Left()] if DFLT__FLAG else [])


def dflt__param_list(xs: list[dflt__Base] = [dflt__Left()]) -> str:
    return dflt__tags(xs)


def dflt__param_ternary(xs: list[dflt__Base] = [dflt__Left()] if DFLT__FLAG else []) -> str:
    return dflt__tags(xs)


def dflt__param_nested(
    xs: list[dflt__Base] = ([dflt__Right()] if DFLT__OFF else [dflt__Deep()]) if DFLT__FLAG else [],
) -> str:
    return dflt__tags(xs)


def dflt__param_call(p: dflt__Point = dflt__Point(3, 4), b: dflt__Base = dflt__Base("Z")) -> str:
    return str(p.x + p.y) + b.tag


def dflt__param_dict(d: dict[str, list[dflt__Base]] = {"a": [dflt__Left()]}) -> int:
    return len(d["a"])


def dflt__param_tuple(t: Sequence[dflt__Base] = (dflt__Left(), dflt__Right())) -> str:
    return dflt__tags(t)


class dflt__Service:
    def run(self, xs: list[dflt__Base] = [dflt__Right()] if DFLT__FLAG else [], n: int = DFLT__COUNT + 1) -> str:
        return dflt__tags(xs) + str(n)


class dflt__Bag[T]:
    def put(self, k: str, x: T, d: dict[str, T] = {}) -> int:
        d[k] = x
        return len(d)

    def count(self, x: T, d: dict[T, int] = {}) -> int:
        d[x] = d.get(x, 0) + 1
        return d[x]

    def mark(self, x: T, s: set[T] = set()) -> int:
        s.add(x)
        return len(s)

    def add(self, x: T, xs: list[T] = []) -> int:
        xs.append(x)
        return len(xs)

    def kw(self, x: T, *, d: dict[str, T] = {}) -> int:
        d[str(len(d))] = x
        return len(d)

    def nested(self, x: T, xs: list[list[T]] = [[]]) -> int:
        xs[0].append(x)
        return len(xs[0])


def dflt__generic_put[T](k: str, x: T, d: dict[str, T] = {}) -> int:
    d[k] = x
    return len(d)


dflt__seeded: list[int] = []


def dflt__seed() -> list[int]:
    dflt__seeded.append(1)
    return [10]


def dflt__kw_seeded(*, xs: list[int] = dflt__seed()) -> int:
    xs.append(1)
    return len(xs)


def test_lambda_factories() -> None:
    p = dflt__Plain()
    assert dflt__tags(p.a) == "L"
    assert dflt__tags(p.b) == "L"
    assert dflt__tags(p.c) == "LD"
    assert dflt__tags(p.d) == "R"
    assert dflt__tags(p.e["l"]) + dflt__tags(p.e["r"]) == "LR"
    assert len(p.f) == 2
    assert dflt__tags(p.g) == "LLL"
    assert dflt__tags(p.h[0]) + dflt__tags(p.h[1]) == "LRD"
    assert p.i["k"].tag == "L"
    assert p.j == [1, 2]
    assert len(p.k) == 0
    assert p.l.tag == "L"
    assert p.m.x == 1 and p.m.y == 2
    n = p.n
    assert n is not None and n.tag == "D"
    assert dflt__tags(p.o[0]["k"]) == "L"
    assert len(p.o[1]["z"]) == 0
    # Every construction runs the factory again: the lists are fresh.
    q = dflt__Plain()
    p.a.append(dflt__Right())
    assert len(q.a) == 1


def test_named_factories() -> None:
    n = dflt__Named()
    assert len(n.a) == 0
    assert len(n.b) == 0
    assert len(n.c) == 0
    assert n.d.tag == "L"
    assert dflt__tags(n.e) == "LR"
    assert n.f.x == 0
    n.a.append(dflt__Left())
    assert len(dflt__Named().a) == 0


def test_inherited_generic_frozen_value() -> None:
    c = dflt__Child()
    assert dflt__tags(c.a) == "L"
    assert dflt__tags(c.extra) == "R"
    assert dflt__tags(dflt__Child(extra=[]).extra) == ""
    f = dflt__Frozen()
    assert dflt__tags(f.items) == "L"
    assert dflt__tags(f.pair) == "LR"
    v = dflt__ValueHolder()
    assert dflt__tags(v.bases) == "D"
    assert v.n == 5
    b = dflt__Box[int]()
    assert len(b.items) == 0
    assert dflt__tags(b.bases) == "L"
    s = dflt__Box[str](items=["x"])
    assert s.items[0] == "x"


def test_parameter_defaults() -> None:
    assert dflt__param_list() == "L"
    assert dflt__param_ternary() == "L"
    assert dflt__param_nested() == "D"
    assert dflt__param_call() == "7Z"
    assert dflt__param_dict() == 1
    assert dflt__param_tuple() == "LR"
    assert dflt__Service().run() == "R4"
    assert dflt__Service().run(n=1) == "R1"


def test_generic_empty_defaults() -> None:
    b = dflt__Bag[int]()
    assert b.put("a", 1) == 1
    assert b.put("b", 2) == 2
    assert b.put("c", 3, {}) == 1
    assert b.count(7) == 1
    assert b.count(7) == 2
    assert b.mark(1) == 1
    assert b.mark(2) == 2
    assert b.add(5) == 1
    s = dflt__Bag[str]()
    assert s.put("k", "v", {}) == 1
    assert dflt__generic_put("a", 1.5) == 1
    assert dflt__generic_put("b", 2.5) == 2
    # Keyword-only and nested defaults of a generic method; an omitted keyword-only default is the callee's own.
    assert b.kw(1) == 1 and b.kw(2) == 2 and b.kw(3, d={}) == 1
    assert b.nested(1) == 1 and b.nested(2) == 2 and b.nested(3, [[]]) == 1
    assert dflt__kw_seeded() == 2 and dflt__kw_seeded() == 3 and dflt__kw_seeded(xs=[]) == 1
    assert len(dflt__seeded) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_lambda_factories, test_lambda_factories.__name__)
    registry.add_test_method(test_named_factories, test_named_factories.__name__)
    registry.add_test_method(test_inherited_generic_frozen_value, test_inherited_generic_frozen_value.__name__)
    registry.add_test_method(test_parameter_defaults, test_parameter_defaults.__name__)
    registry.add_test_method(test_generic_empty_defaults, test_generic_empty_defaults.__name__)
