# natpy-test: kind=case expect=run
# summary: comprehensions whose clauses, conditions, element or consumer change what they iterate (a field dropped, a
#   list appended to or cleared by a dunder, a walrus over the source), next to ones that read a dict, its views and
#   nested containers in place
# exercises: 03-semantics/control-flow.md, 04-compiler-internals/refcount-elision.md
from __future__ import annotations

from test_registry import ITestRegistry


class Box:
    n: int
    name: str
    tags: dict[str, int]

    def __init__(self, n: int, name: str) -> None:
        self.n = n
        self.name = name
        self.tags = {name: n, "z": 0}

    def __repr__(self) -> str:
        return f"Box({self.n})"


class Holder:
    boxes: list[Box]
    by: dict[str, Box]

    def __init__(self) -> None:
        self.boxes = [Box(i, f"b{i}") for i in range(4)]
        self.by = {b.name: b for b in self.boxes}

    def names(self) -> list[str]:
        return [b.name for b in self.boxes if b.n > 0]

    def totals(self) -> dict[str, int]:
        return {k: v.n + len(k) for k, v in self.by.items()}

    def drop(self) -> int:
        self.boxes = []
        return 1

    def risky(self) -> list[int]:
        return [b.n * self.drop() for b in self.boxes]


class Maker:
    k: int

    def __init__(self, k: int) -> None:
        self.k = k

    @property
    def fresh(self) -> Holder:
        h = Holder()
        h.boxes = [Box(self.k + i, f"m{i}") for i in range(4)]
        h.by = {b.name: b for b in h.boxes}
        return h

    def read(self) -> list[int]:
        return [b.n for b in self.fresh.boxes]


class Evil:
    n: int
    src: list[Evil]


    def __init__(self, n: int, src: list[Evil]) -> None:
        self.n = n
        self.src = src

    def __lt__(self, other: Evil) -> bool:
        if len(self.src) < 6:
            self.src.append(Evil(self.n - 10, self.src))
        return self.n < other.n

    def __bool__(self) -> bool:
        if self.n == 1:
            self.src.clear()
        return False


def test_comprehension_live_sources() -> None:
    h = Holder()
    print(h.names(), sorted(h.totals().items()))
    print(h.risky(), h.boxes)
    d: dict[str, int] = {"a": 1, "b": 2, "c": 3}
    print(sum(v for v in d.values()), sum(d[k] for k in d), sorted(k + "!" for k in d.keys()))
    print(sorted((v, k) for k, v in d.items()), sorted(kv[1] for kv in d.items()))
    t = 0
    seen: list[str] = []
    for k, v in d.items():
        t += v * len(k)
        if v == 2:
            continue
        t += 100
    print(t)
    for key in d:
        seen.append(key)
    seen.sort()
    print(seen)
    for v2 in d.values():
        if v2 > 2:
            break
    else:
        print("no")
    for kk, vv in d.items():
        vv = vv + 1
        kk = kk + "x"
        t += vv + len(kk)
    print(t)
    n = {"q": {"r": [1, 2]}, "s": {"t": [3]}}
    print(sorted(x for inner in n.values() for xs in inner.values() for x in xs))
    print(sorted(a + b for a, m in n.items() for b in m))
    ys = [1, 2, 3]
    print([(ys := [y]) for y in ys], ys)
    zs = [1, 2]
    print([zs.append(z + 5) for z in zs if len(zs) < 5], zs)
    ev: list[Evil] = []
    for i in range(3):
        ev.append(Evil(i, ev))
    print(min(e for e in ev).n, len(ev))
    print(any(e for e in ev), len(ev))
    print([x for x in [[1], [2, 3]] if any(y > 2 for y in x)])
    print({w for w in "hello world".split() if w in d or len(w) > 2} == {"hello", "world"})
    print([[c for c in w] for w in ["ab", "c"]])
    print(list(x * 2 for x in ys), tuple(b.name for b in h.by.values() if b.n == 1))
    opt: list[Box | None] = [None, Box(3, "x")]
    print([o.n for o in opt if o is not None], [o is None for o in opt])
    m = Maker(5)
    print(m.read(), sum(b.n for b in m.fresh.boxes), sorted(k for k in m.fresh.by), sorted(
        b.n for b in m.fresh.by.values()))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_comprehension_live_sources, test_comprehension_live_sources.__name__)
