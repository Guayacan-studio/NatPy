# natpy-test: kind=case expect=run
# summary: loops that append to one list or store into a dict while reading another container, and the same shapes
#   where the two are one object under two names
# exercises: 04-compiler-internals/refcount-elision.md
from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


@value_type
@dataclass
class P:
    x: int
    y: int

    def total(self) -> int:
        return self.x + self.y


def value_elements(d: dict[str, P], ps: list[P | None], ts: list[tuple[P, int]]) -> list[int]:
    t = [sum(q.total() * n for q, n in ts), sum(v.total() for v in d.values())]
    n = 0
    # A store to the target: the containers are not read again, since NatPy's targets are copies.
    for v in d.values():
        v.x += 1
        n += v.total()
    t.append(n)
    for p in ps:
        if p is not None:
            p.x += 5
            t.append(p.total())
    for q, k in ts:
        q.y = k
        t.append(q.total())
    return t


def dunder_alias() -> int:
    out: list[int] = [1, 2]
    ys = out.__iadd__([3])
    n = 0
    for y in ys:
        n += 1
        if n < 40:
            out.append(y)
    return n


class Node:
    name: str
    kids: list[Node]

    def __init__(self, name: str) -> None:
        self.name = name
        self.kids = []


def count(words: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for w in words:
        k = w.lower()
        counts[k] = counts.get(k, 0) + 1
    return counts


def grow(xs: list[int]) -> list[int]:
    ys = xs
    for x in xs:
        if len(ys) < 6:
            ys.append(x * 10)
    return xs


def copy_out(xs: list[str]) -> list[str]:
    out: list[str] = []
    for x in xs:
        out.append(x)
    for x in xs:
        out.append(x + "!")
    return out


def leak(xs: list[str], sink: list[list[str]]) -> int:
    out: list[str] = []
    sink.append(out)
    n = 0
    out.append("a")
    for x in sink[0]:
        n += 1
        if n < 4:
            out.append(x + "b")
    return n


def pairs(ps: list[tuple[str, int]]) -> dict[str, list[int]]:
    d: dict[str, list[int]] = {}
    for k, v in ps:
        if k not in d:
            d[k] = []
        d[k].append(v)
    return d


def swap(d: dict[str, int]) -> dict[int, str]:
    inv: dict[int, str] = {}
    names: list[str] = []
    for k, v in d.items():
        inv[v] = k
        names.append(k)
    names.sort()
    print(names)
    return inv


def nodes(root: Node) -> list[str]:
    todo: list[Node] = [root]
    out: list[str] = []
    for n in todo:
        for k in n.kids:
            todo.append(k)
        out.append(n.name)
    return out


def held(ds: dict[str, list[str]]) -> list[str]:
    out: list[str] = []
    for x in ds["a"]:
        ds["a"] = ["new"]
        out.append(x)
    return out


def same(ds: dict[str, list[int]]) -> int:
    n = 0
    for x in ds["a"]:
        if len(ds["a"]) < 5:
            ds["a"].append(x)
        n += 1
    return n


def lines(text: str) -> tuple[dict[str, int], list[str]]:
    c: dict[str, int] = {}
    seen: set[str] = set()
    long: list[str] = []
    for line in text.splitlines():
        for word in line.strip().split(" "):
            c[word] = c.get(word, 0) + 1
            if word not in seen:
                seen.add(word)
                long.append(word)
    return c, long


def reuse(xs: list[str]) -> str:
    x = "none"
    for x in xs:
        x = x + "?"
    return x


def last(xs: list[str]) -> str:
    x = "none"
    for x in xs:
        pass
    return x


def test_loops_filling_containers() -> None:
    print(sorted(count(["A", "b", "a"]).items()))
    print(grow([1, 2, 3]))
    print(copy_out(["p", "q"]), leak(["x"], []))
    print(sorted(pairs([("a", 1), ("b", 2), ("a", 3)]).items()))
    print(sorted(swap({"x": 1, "y": 2}).items()))
    root = Node("r")
    root.kids = [Node("a"), Node("b")]
    root.kids[0].kids.append(Node("c"))
    print(nodes(root))
    print(held({"a": ["1", "2", "3"]}), same({"a": [1, 2]}))
    c, long = lines("a b a\n c d\nb")
    print(sorted(c.items()), long)
    print(reuse(["a", "b"]), last(["a", "b"]))
    flags = [True, False, True]
    out: list[bool] = []
    for f in flags:
        out.append(not f)
    print(out, [a if f else b for f, (a, b) in zip(flags, [("1", "2"), ("3", "4"), ("5", "6")])])
    print(dunder_alias())
    print(value_elements({"a": P(1, 2), "b": P(3, 4)}, [P(1, 1), None], [(P(5, 6), 2), (P(7, 8), 3)]))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_loops_filling_containers, test_loops_filling_containers.__name__)
