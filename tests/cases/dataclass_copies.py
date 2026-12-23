# natpy-test: kind=case expect=run
# summary: `deepcopy` of dataclasses that hold themselves, directly or through each other; `asdict` of nullable fields
#   and `astuple`, whose argument is evaluated once; a field named like a C++ keyword
# exercises: 01-type-system/dataclasses.md §1, §3, §4

from __future__ import annotations

import copy
from dataclasses import asdict, astuple, dataclass, field

from natpy import value_type

from test_registry import ITestRegistry


@dataclass
class Node:
    name: str
    kids: list[Node] = field(default_factory=list)
    by: dict[str, Node] = field(default_factory=dict)


@dataclass
class Left:
    rights: list[Right]
    n: int


@dataclass
class Right:
    lefts: list[Left]
    s: str


@dataclass
class P:
    name: str
    k: int | None = None
    s: str | None = None
    t: tuple[int, str] | None = None


@value_type
@dataclass
class V:
    x: int
    y: str | None = None

    def as_dict(self) -> dict[str, object | None]:
        return asdict(self)

    def as_tuple(self) -> tuple[int, str | None]:
        return astuple(self)


@dataclass
class W:
    template: int
    new: str

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def make(calls: list[int]) -> W:
    calls.append(1)
    return W(1, "a")


def tree(calls: list[int]) -> Node:
    calls.append(1)
    return Node("x", [Node("y")])


def show(d: dict[str, object | None]) -> str:
    return ",".join([f"{k}={d[k]}" for k in sorted(d)])


def test_deepcopy_of_a_tree() -> None:
    n = Node("r", [Node("k"), Node("l", [Node("m")])], {"q": Node("z")})
    m = copy.deepcopy(n)
    m.kids[1].kids[0].name = "changed"
    m.by["q"].name = "changed"
    assert n.kids[1].kids[0].name == "m"
    assert n.by["q"].name == "z"
    assert m.kids[0].name == "k"


def test_deepcopy_of_mutual_classes() -> None:
    a = Left([Right([Left([], 1)], "s")], 2)
    b = copy.deepcopy(a)
    b.rights[0].lefts[0].n = 9
    assert a.rights[0].lefts[0].n == 1
    assert b.rights[0].s == "s"


def test_asdict_nullable() -> None:
    assert show(asdict(P("a"))) == "k=None,name=a,s=None,t=None"
    assert show(asdict(P("b", 1, "c", (1, "z")))) == "k=1,name=b,s=c,t=(1, 'z')"
    assert show(V(1).as_dict()) == "x=1,y=None"
    assert V(2, "w").as_tuple() == (2, "w")
    d = asdict(P("a", 2))
    assert d["k"] is not None
    assert d["s"] is None


def test_argument_runs_once() -> None:
    calls: list[int] = []
    assert astuple(make(calls)) == (1, "a")
    assert sorted(asdict(make(calls))) == ["new", "template"]
    assert copy.deepcopy(make(calls)).new == "a"
    assert copy.deepcopy(tree(calls)).kids[0].name == "y"
    assert len(calls) == 4
    assert sorted(W(1, "b").as_dict()) == ["new", "template"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_deepcopy_of_a_tree, test_deepcopy_of_a_tree.__name__)
    registry.add_test_method(test_deepcopy_of_mutual_classes, test_deepcopy_of_mutual_classes.__name__)
    registry.add_test_method(test_asdict_nullable, test_asdict_nullable.__name__)
    registry.add_test_method(test_argument_runs_once, test_argument_runs_once.__name__)
