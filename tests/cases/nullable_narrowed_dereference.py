# natpy-test: kind=case expect=run
# summary: every way to make a `T | None` safe to dereference still compiles -- `if x is not None`,
#          `assert`, an early-return guard, `and`/`or` chains, attribute-chain narrowing -- and the
#          operations that legitimately accept None stay legal (`==`/`is` comparisons, truthiness,
#          `x or default`, `str % None`, None as the left side of `in`)
# exercises: 01-type-system/nullability.md
from __future__ import annotations

from typing import Callable

from test_registry import ITestRegistry


class Node:
    v: int
    nxt: Node | None

    def __init__(self, v: int) -> None:
        self.v = v
        self.nxt = None

    def get(self) -> int:
        return self.v


def by_if(n: Node | None) -> int:
    if n is not None:
        return n.v + n.get()
    return -1


def by_assert(n: Node | None) -> int:
    assert n is not None
    return n.get()


def by_guard(n: Node | None) -> int:
    if n is None:
        return -1
    return n.v


def by_and(n: Node | None) -> bool:
    return n is not None and n.v > 0


def by_chain(n: Node) -> int:
    if n.nxt is not None:
        return n.nxt.v
    return 0


def by_ordering(a: int | None, b: int | None) -> bool:
    if a is not None and b is not None:
        return a < b
    return False


def by_len(xs: list[int] | None) -> int:
    if xs is None:
        return 0
    return len(xs) + sum(xs)


def by_iteration(xs: list[int] | None) -> int:
    total = 0
    if xs:
        for x in xs:
            total += x
    return total


def by_callable(f: Callable[[int], int] | None) -> int:
    if f is not None:
        return f(2)
    return 0


def still_legal(a: int | None, b: int | None, s: str | None, d: dict[str, int]) -> list[str]:
    out: list[str] = []
    out.append(str(a == b))
    out.append(str(a is None))
    out.append(str(a != 3))
    out.append(str(bool(s)))
    out.append(str(None in [a, b]))
    out.append("%s" % a)
    out.append(str(a or 7))
    out.append(str(s or "dflt"))
    out.append(str("k" in d))
    return out


def test_narrowing() -> None:
    n = Node(4)
    n.nxt = Node(9)
    assert by_if(n) == 8
    assert by_if(None) == -1
    assert by_assert(n) == 4
    assert by_guard(None) == -1
    assert by_guard(n) == 4
    assert by_and(n)
    assert not by_and(None)
    assert by_chain(n) == 9
    assert by_chain(Node(1)) == 0
    assert by_ordering(1, 2)
    assert not by_ordering(None, 2)
    assert by_len([1, 2, 3]) == 9
    assert by_len(None) == 0
    assert by_iteration([1, 2, 3]) == 6
    assert by_iteration(None) == 0
    assert by_callable(lambda x: x * 10) == 20
    assert by_callable(None) == 0


def test_legal_none_uses() -> None:
    assert still_legal(None, None, None, {"k": 1}) == ["True", "True", "True", "False", "True", "None", "7", "dflt", "True"]
    assert still_legal(3, 3, "x", {}) == ["True", "False", "False", "True", "False", "3", "3", "x", "False"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_narrowing, test_narrowing.__name__)
    registry.add_test_method(test_legal_none_uses, test_legal_none_uses.__name__)
