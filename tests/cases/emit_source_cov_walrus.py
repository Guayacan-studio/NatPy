# natpy-test: kind=case expect=run
# summary: a walrus target that is the receiver, an argument or part of the test of the same statement, bound
#   directly, in a comprehension of each kind and beside a lambda: the receiver and the arguments read before
#   it keep the old object
# exercises: 03-semantics/control-flow.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

from collections.abc import Callable
from test_registry import ITestRegistry


class C:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def add(self, o: object, k: int = 0) -> str:
        return f"{self.n}:{k}"

    def apply(self, o: object, f: Callable[[int], int]) -> str:
        return f"{self.n}:{f(1)}"


def pair(p: tuple[int, int], k: int) -> int:
    return p[0] + p[1] + k


def opt(p: tuple[int, int] | None, k: int) -> int:
    return k if p is None else p[0]


def recv() -> list[str]:
    out: list[str] = []
    x = C(1)
    y = C(2)
    z = 0
    out.append(x.add((x := y), (z := 3)))
    x = C(1)
    out.append(x.apply((x := y), lambda q: q + 1))
    x = C(1)
    out.append(x.add({(x := C(k)).n for k in range(3)}))
    x = C(1)
    out.append(x.add({k: (x := C(k)).n for k in range(3)}))
    x = C(1)
    out.append(x.add([(x := C(k)).n for k in range(3)]))
    out.append(str(x.n) + str(z))
    w = 0
    x = C(1)
    out.append(x.add([(w := k) for k in range(3)], (x := y).n))
    v = "ab"
    out.append(v.replace("a", (u := "c") + (v := "d")))
    out.append(f"{w}{u}{v}")
    return out


def held() -> list[int]:
    p = (1, 2)
    y = 0
    a = pair(p, (y := 3))
    q = C(4)
    if (q := C(q.n + 1)).n == 5:
        a += q.n
    return [a, y, opt(None, (y := 9)), opt((5, 6), y)]
K: type = type(3)


def same(x: object) -> bool:
    return type(x) == K


def chain(a: list[int], b: list[int]) -> list[int]:
    n = 0
    m = 0
    if (n := len(a)) > 0 and (m := len(b)) > 0:
        return [n, m]
    return [n, m]


def test_walrus() -> None:
    assert str(recv()) == "['1:3', '1:2', '1:0', '1:0', '1:0', '23', '1:2', 'cdb', '2cd']"
    assert str(held()) == '[11, 3, 9, 5]'
    assert same(4)
    assert not same("a")
    assert str(chain([1], [2, 3])) == '[1, 2]'
    assert str(chain([], [1])) == '[0, 0]'


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_walrus, test_walrus.__name__)
