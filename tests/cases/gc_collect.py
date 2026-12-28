# natpy-test: kind=case expect=run
# summary: gc.collect() -- by the time it returns, an object dropped before the call has been
#   finalized (SGCL forces and waits for a full cycle; CPython and --no-gc refcounting already
#   finalized it at the drop); it returns an int, and a generation outside 0..2 raises ValueError;
#   a cycle through a nullable value type is collected wherever a plain one is (not by --no-gc)
# exercises: 05-stdlib/scope-triage.md (gc), 01-type-system/memory-model.md
from __future__ import annotations

import gc
from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


class Tracked:
    name: str
    log: list[str]

    def __init__(self, name: str, log: list[str]) -> None:
        self.name = name
        self.log = log

    def __del__(self) -> None:
        self.log.append(self.name)


def drop_one(log: list[str]) -> None:
    t = Tracked("dropped", log)
    assert t.name == "dropped"


def test_collect_finalizes_dropped() -> None:
    log: list[str] = []
    drop_one(log)
    assert gc.collect() >= 0
    assert log == ["dropped"]


def test_collect_generations() -> None:
    assert gc.collect(0) >= 0 and gc.collect(1) >= 0 and gc.collect(2) >= 0
    for bad in [-1, 3]:
        try:
            gc.collect(bad)
            assert False
        except ValueError as e:
            assert str(e) == "invalid generation"


@value_type
@dataclass(frozen=True)
class Link:
    to: Node
    weight: int


class Node:
    name: str
    log: list[str]
    plain: Node | None
    link: Link | None
    links: list[Link | None]

    def __init__(self, name: str, log: list[str]) -> None:
        self.name = name
        self.log = log
        self.plain = None
        self.link = None
        self.links = [None] * 3

    def __del__(self) -> None:
        self.log.append(self.name)


def drop_cycle(name: str, log: list[str]) -> None:
    n = Node(name, log)
    if name == "plain":
        n.plain = n
    elif name == "link":
        n.link = Link(n, 1)
    else:
        n.links[1] = Link(n, 1)


def dies_in_a_cycle(name: str) -> bool:
    log: list[str] = []
    drop_cycle(name, log)
    gc.collect()
    return log == [name]


def test_collect_cycles_through_nullable_value_types() -> None:
    plain = dies_in_a_cycle("plain")
    assert dies_in_a_cycle("link") == plain
    assert dies_in_a_cycle("links") == plain


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_collect_finalizes_dropped, test_collect_finalizes_dropped.__name__)
    registry.add_test_method(test_collect_generations, test_collect_generations.__name__)
    name = test_collect_cycles_through_nullable_value_types.__name__
    registry.add_test_method(test_collect_cycles_through_nullable_value_types, name)
