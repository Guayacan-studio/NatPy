# natpy-test: kind=case expect=run
# summary: any/all/sum/min/max/str.join/list/set/sorted over a comprehension written in the call: any and all
#   stop at the deciding element, an empty min/max raises, floats sum compensated, a lone joined item is itself
# exercises: 03-semantics/control-flow.md
from __future__ import annotations

from test_registry import ITestRegistry


class Box:
    n: int
    name: str
    w: float

    def __init__(self, n: int, name: str) -> None:
        self.n = n
        self.name = name
        self.w = n * 0.5

    def __lt__(self, o: Box) -> bool:
        return self.n < o.n


def noisy(x: int, seen: list[int]) -> bool:
    seen.append(x)
    return x == 2


def test_comprehension_consumers() -> None:
    xs = [3, 1, 2, 5]
    bs = [Box(i, f"b{i}") for i in xs]
    seen: list[int] = []
    print(any(noisy(x, seen) for x in [1, 2, 3, 4]), seen)
    print(all(b.n for b in bs), any(b.name for b in bs if b.n > 9))
    print(sum(b.n for b in bs), sum((b.w for b in bs), 0.5), sum(x > 1 for x in xs), sum(1 for x in xs if x > 1))
    print(max(b.n for b in bs), min(b.w for b in bs), max(b.name for b in bs), max((b.n for b in bs if b.n > 10), default=-1))
    print(max(b for b in bs).n, (1, "b1"), max((b.name for b in bs), key=len))
    print(",".join(b.name for b in bs), "-".join(str(x) for x in xs if x > 9) == "", "".join(f"{x}" for x in xs))
    print(list(x * 2 for x in xs), sorted(b.name for b in bs), len(set(x % 2 for x in xs)), tuple(x for x in xs))
    print(sum(x * y for x in xs for y in xs if x != y), any(x == 9 for x in range(10)))
    print(dict((x, x * x) for x in xs)[3])
    try:
        print(max(x for x in xs if x > 100))
    except ValueError as e:
        print(e)
    ys = [1, 2, 3]
    print([ys.append(y + 10) is None for y in ys if len(ys) < 6], ys)


def test_containers_a_local_takes() -> None:
    maybe: list[int | None] = [1, None, 4]
    xs = [3, 1, 2]
    odd = set(x % 2 for x in xs)
    more: set[int] = set(x + 1 for x in xs)
    frozen = frozenset(x for x in xs if x > 1)
    pairs = dict((x, str(x)) for x in xs)
    data = bytes(x for x in xs)
    print(sorted(odd), sorted(more), sorted(frozen), pairs[3], data)
    odd = set(m for m in maybe if m)
    print(sorted(odd), sorted(odd - more))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_comprehension_consumers, test_comprehension_consumers.__name__)
    registry.add_test_method(test_containers_a_local_takes, test_containers_a_local_takes.__name__)
