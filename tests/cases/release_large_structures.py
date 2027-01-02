# natpy-test: kind=case expect=run
# summary: structures of many objects, and a chain deeper than any stack, are freed whatever holds them (a field, a list,
#   a dict, a set, tuples); a `__del__` in one runs exactly once for each object, and never before its last use; an
#   abandoned generator inside one runs its `finally` once; structures built by one thread die in another; what is still
#   used survives the structure that shared it
# exercises: 01-type-system/memory-model.md §4, §4b, dunder-methods.md §1

from __future__ import annotations

import gc
import threading
import time
from collections.abc import Iterator

from test_registry import ITestRegistry


class Node:
    left: Node | None
    right: Node | None
    value: int

    def __init__(self, value: int) -> None:
        self.left = None
        self.right = None
        self.value = value


def _tree(depth: int) -> Node:
    n = Node(depth)
    if depth > 0:
        n.left = _tree(depth - 1)
        n.right = _tree(depth - 1)
    return n


def _chain(n: int) -> Node:
    first = Node(0)
    for i in range(1, n):
        new = Node(i)
        new.left = first
        first = new
    return first


def _sum(n: Node | None) -> int:
    if n is None:
        return 0
    return n.value + _sum(n.left) + _sum(n.right)


def _collect() -> None:
    for _ in range(4):
        gc.collect()


def test_trees_and_chains() -> None:
    total = 0
    for _ in range(20):
        t = _tree(12)
        total += _sum(t)
    assert total == 20 * 8178
    c = _chain(200000)
    assert c.value == 199999
    c = Node(1)
    assert c.left is None
    time.sleep(0.001)
    _collect()


def test_containers() -> None:
    kept = Node(7)
    for _ in range(3):
        nodes = [Node(i) for i in range(20000)]
        nodes.append(kept)
        by_value = {n.value: n for n in nodes}
        distinct = set(nodes)
        pairs = [(i, n) for i, n in enumerate(nodes)]
        assert len(nodes) == 20001 and len(by_value) == 20000 and len(distinct) == 20001
        nodes.clear()
        assert len(nodes) == 0
        assert pairs[19999][1].value == 19999
        del pairs[10:]
        assert sum(p[1].value for p in pairs) == 45
        nodes = [kept] * 50000
        del nodes[1:]
        assert nodes == [kept]
    _collect()
    assert kept.value == 7


class Counted:
    """Logs its death, and which of its parts it still had."""

    ident: int
    log: list[int]
    part: Node
    next: Counted | None

    def __init__(self, ident: int, log: list[int]) -> None:
        self.ident = ident
        self.log = log
        self.part = Node(ident)
        self.next = None

    def __del__(self) -> None:
        assert self.part.value == self.ident
        self.log.append(self.ident)


def _drop_counted(log: list[int], n: int) -> None:
    items = [Counted(i, log) for i in range(n)]
    assert len(log) == 0
    first = Counted(n, log)
    for i in range(n + 1, 2 * n):
        new = Counted(i, log)
        new.next = first
        first = new
    assert len(log) == 0
    assert items[n - 1].ident == n - 1 and first.ident == 2 * n - 1


def test_finalizers_of_large_structures() -> None:
    log: list[int] = []
    _drop_counted(log, 5000)
    # A collection finds what an object held only once the object is gone.
    for _ in range(50):
        _collect()
        if len(log) == 10000:
            break
    assert sorted(log) == list(range(10000))


class Guarded:
    """Holds a generator that stops inside a `try`."""

    steps: Iterator[int]
    tree: Node

    def __init__(self, log: list[int]) -> None:
        self.steps = _guarded(log)
        self.tree = _tree(13)


def _guarded(log: list[int]) -> Iterator[int]:
    try:
        yield 1
        yield 2
    finally:
        log.append(1)


def _drop_guarded(log: list[int]) -> None:
    g = Guarded(log)
    for v in g.steps:
        assert v == 1
        break
    assert g.tree.value == 13


def test_generator_in_a_large_structure() -> None:
    log: list[int] = []
    _drop_guarded(log)
    _collect()
    assert log == [1]


def test_built_here_dropped_there() -> None:
    slots: list[Node] = []
    ready = threading.Event()
    done = threading.Event()
    seen: list[int] = []

    def consume() -> None:
        while ready.wait():
            ready.clear()
            t = slots.pop()
            seen.append(t.value)
            done.set()
            if t.value == 0:
                return

    consumer = threading.Thread(target=consume)
    consumer.start()
    for left in range(9, -1, -1):
        t = _tree(13)
        t.value = left
        slots.append(t)
        ready.set()
        assert done.wait(30.0)
        done.clear()
    consumer.join()
    assert seen == list(range(9, -1, -1))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_trees_and_chains, test_trees_and_chains.__name__)
    registry.add_test_method(test_containers, test_containers.__name__)
    registry.add_test_method(test_finalizers_of_large_structures, test_finalizers_of_large_structures.__name__)
    registry.add_test_method(test_generator_in_a_large_structure, test_generator_in_a_large_structure.__name__)
    registry.add_test_method(test_built_here_dropped_there, test_built_here_dropped_there.__name__)
