# natpy-test: kind=case expect=run
# summary: `set(g)` and `frozenset(g)` of a generator expression, whose items' `__hash__` and `__eq__` change what is iterated:
#   a list cleared, grown or rebound, a dict's values replaced and the dict rebound
# exercises: 04-compiler-internals/refcount-elision.md, 02-runtime-library/collections.md
from __future__ import annotations

from test_registry import ITestRegistry


class Bag:
    nodes: list[Node]
    named: dict[int, Node]
    mode: str

    def __init__(self, mode: str, count: int) -> None:
        self.mode = mode
        self.nodes = [Node(i, self) for i in range(count)]
        self.named = {i: Node(i, self) for i in range(count)}

    def disturb(self, by: int) -> None:
        if self.mode == "clear":
            self.nodes.clear()
        elif self.mode == "rebind":
            self.nodes = []
            self.named = {}
        elif self.mode == "grow" and len(self.nodes) < 5000:
            self.nodes.extend([Node(100 + i % 3, self) for i in range(5000)])
        elif self.mode == "replace":
            for i in range(len(self.named)):
                self.named[i] = Node(50 + i, self)
            for i in range(len(self.nodes)):
                self.nodes[i] = Node(50 + i, self)


class Node:
    k: int
    bag: Bag

    def __init__(self, k: int, bag: Bag) -> None:
        self.k = k
        self.bag = bag

    def __hash__(self) -> int:
        if self.k == 1:
            self.bag.disturb(1)
        return self.k

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Node) and other.k == self.k


class Clash:
    k: int
    others: list[Clash]

    def __init__(self, k: int, others: list[Clash]) -> None:
        self.k = k
        self.others = others

    def __hash__(self) -> int:
        return 1

    def __eq__(self, other: object) -> bool:
        self.others.clear()
        return isinstance(other, Clash) and other.k == self.k


def of_field(b: Bag) -> list[int]:
    return sorted([n.k for n in set(n for n in b.nodes)])


def of_parameter(nodes: list[Node]) -> list[int]:
    return sorted([n.k for n in frozenset(n for n in nodes if n.k >= 0)])


def of_lists(b: Bag, nodes: list[Node]) -> int:
    return len(set(b.nodes)) + len(frozenset(nodes)) * 100 + len({*b.nodes}) * 10000


def nested(b: Bag) -> int:
    return len(set(m for _ in range(2) for m in b.nodes))


def test_lists() -> None:
    for mode in ["none", "clear", "rebind", "grow", "replace"]:
        print(mode, of_field(Bag(mode, 6)), nested(Bag(mode, 6)))
    for mode in ["none", "clear", "grow", "replace"]:
        print(mode, of_parameter(Bag(mode, 6).nodes), of_lists(Bag(mode, 6), Bag(mode, 6).nodes))
    others: list[Clash] = []
    for i in range(6):
        others.append(Clash(i, others))
    print(len(set(c for c in others)), len(others))


def test_dicts() -> None:
    for mode in ["none", "rebind"]:
        print(mode, sorted([n.k for n in set(n for n in Bag(mode, 4).named.values())]))
    for mode in ["none", "rebind"]:
        b = Bag(mode, 4)
        print(mode, len(set(v for v in b.named.values())), len(frozenset(v for k, v in Bag(mode, 4).named.items() if k < 9)))
    c = Bag("replace", 4)  # which value comes first is not the same everywhere
    print(len(set(v for v in c.named.values())) > 0, len(set(v for _, v in c.named.items())) > 0)


def test_inert_items(words: list[str] | None = None) -> None:
    xs = [3, 1, 3, 2]
    text = ["b", "a", "b"] if words is None else words
    print(sorted(set(x * 2 for x in xs)), sorted(frozenset(w for w in text if w)), len(set((x, w) for x in xs for w in text)))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_lists, test_lists.__name__)
    registry.add_test_method(test_dicts, test_dicts.__name__)
    registry.add_test_method(test_inert_items, test_inert_items.__name__)
