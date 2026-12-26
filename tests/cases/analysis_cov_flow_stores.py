# natpy-test: kind=case expect=run
# summary: what a `for`, an unpacking and a rebound closure store and read: a loop that stores into an attribute or an item
#   reads its base (so the base is not given up before the loop), an unpacking rebinds each name (so no alias borrows it),
#   a closure bound to a name that other statements rebind; and names bound by loops whose condition is constant
# exercises: 04-compiler-internals/refcount-elision.md, 03-semantics/control-flow.md §1b, §5
from __future__ import annotations

from collections.abc import Callable, Iterator

from test_registry import ITestRegistry


class P:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class Holder:
    p: P

    def __init__(self, p: P) -> None:
        self.p = p

    def lazily(self, xs: list[int]) -> Iterator[int]:
        # The generator expression keeps `f`, and `f` this object.
        f = lambda v: v + self.p.n
        return (f(x) for x in xs)


# `q = p` would give `p` up if the loop did not read it.
def into_attribute(xs: list[int]) -> int:
    p = P(0)
    q = p
    for p.n in xs:
        pass
    return q.n


def into_attribute_of_pair(xs: list[tuple[int, int]]) -> int:
    p = P(0)
    kept: list[P] = []
    kept.append(p)
    kept.clear()
    s = 0
    for a, p.n in xs:
        s += a
    return s


def into_item(xs: list[int]) -> list[int]:
    d = [0, 0]
    e = d
    for d[1] in xs:
        pass
    return e


def into_own_item(xs: list[int]) -> list[int]:
    seen: list[int] = []
    for xs[2] in xs:
        seen.append(xs[2])
    return seen


def into_field(h: Holder, ps: list[P]) -> int:
    s = 0
    for h.p in ps:
        s = s * 10 + h.p.n
    return s


# `c` is the first object, whatever `p` is afterwards.
def alias_of_unpacked(p: P, q: P) -> int:
    c = p
    p, q = P(3), P(4)
    return c.n * 100 + p.n * 10 + q.n


def swaps() -> int:
    p = P(1)
    q = P(2)
    c = p
    p, q = q, p
    r = p
    [p, (q, *_)] = P(5), (P(6), P(7))
    return c.n * 1000 + r.n * 100 + p.n * 10 + q.n


# Each lambda reads its own captures, and none outlives the call.
def rebound_closures(p: P, other: Callable[[], int]) -> int:
    f = lambda: p.n
    a = f()
    f = lambda: 2
    a = a * 10 + f()
    f = other
    a = a * 10 + f()
    g: Callable[[], int] = lambda: p.n + 1
    return a * 10 + g()


def closure_as_key(p: P) -> int:
    f = lambda: p.n
    d: dict[int, Callable[[], int]] = {}
    d[f()] = f
    return d[p.n]()


def list_targets(xs: list[tuple[int, int]]) -> int:
    f = lambda: [a * b for [a, b] in xs]
    return sum(f()) + sum([a for [a, _] in xs])


def constant_conditions(a: bool) -> int:
    while not False:
        x = 3
        if a:
            break
        a = True
    while -1:
        y = 4
        break
    while False:
        z = x
    return x * 10 + 4


# The checker drops the operand after a test that decides the expression.
def dropped_operand(p: P, a: bool) -> bool:
    return isinstance(p, P) or into_attribute([1 if a else 2]) > 1


# A method named like a container's keeps what it is given, so the caller's local is given up or shared, not borrowed.
class Kept:
    items: list[P]

    def __init__(self) -> None:
        self.items = []

    def appendleft(self, p: P) -> None:
        self.items.insert(0, p)

    def add_done_callback(self, p: P) -> None:
        self.items.append(p)


def kept_items() -> list[int]:
    k = Kept()
    p = P(1)
    k.appendleft(p)
    q = P(2)
    k.appendleft(q)
    r = P(3)
    k.add_done_callback(r)
    q = P(4)
    return [x.n for x in k.items] + [p.n, q.n]


def deleted_and_bound(n: int) -> int:
    i = 0
    x = 1
    while i < n:
        i += 1
        del x
        x = i * 2
    return x


total: int = 5


def deleted_global() -> int:
    global total
    before = total
    del total
    total = before + 1
    return total


def declared_only(p: P) -> int:
    p.n: int
    p.n = 8
    return p.n


def test_stores() -> None:
    assert into_attribute([1, 2, 3]) == 3 and into_attribute([]) == 0
    assert into_attribute_of_pair([(1, 2), (3, 4)]) == 4
    assert into_item([5, 6]) == [0, 6]
    assert into_own_item([1, 2, 3]) == [1, 2, 2]
    assert into_field(Holder(P(9)), [P(1), P(2)]) == 12
    assert alias_of_unpacked(P(1), P(2)) == 134
    assert kept_items() == [2, 1, 3, 1, 4]
    assert swaps() == 1256
    assert list_targets([(2, 3), (4, 5)]) == 32


def test_closures() -> None:
    assert rebound_closures(P(1), lambda: 7) == 1272
    assert closure_as_key(P(6)) == 6
    assert list(Holder(P(1)).lazily([1, 2])) == [2, 3]


def test_bindings() -> None:
    assert constant_conditions(False) == 34
    assert dropped_operand(P(1), True)
    assert deleted_and_bound(3) == 6
    assert deleted_global() == 6
    assert declared_only(P(1)) == 8


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_stores, test_stores.__name__)
    registry.add_test_method(test_closures, test_closures.__name__)
    registry.add_test_method(test_bindings, test_bindings.__name__)
