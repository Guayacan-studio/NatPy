# natpy-test: kind=case expect=run
# summary: a store that replaces the object its value is read from, long chains of owners, next() with an evaluated
#   default, truth tests of an object, spreads of a computed tuple, aliases that share a default, operators and tests
#   decided by type only where the type proves them
# exercises: 01-type-system/memory-model.md, 03-semantics/control-flow.md, 01-type-system/unions.md
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from natpy import value_type

from test_registry import ITestRegistry


class Node:
    val: int
    nxt: Node | None

    def __init__(self, val: int, nxt: Node | None) -> None:
        self.val = val
        self.nxt = nxt


class Ring:
    val: int
    nxt: Ring

    def __init__(self, val: int) -> None:
        self.val = val
        self.nxt = self


def build(n: int) -> Node | None:
    head: Node | None = None
    for i in range(n):
        head = Node(i, head)
    return head


def test_cursor_is_the_last_owner() -> None:
    cur = build(1000)
    total = 0
    while cur is not None:
        total += cur.val
        cur = cur.nxt
    assert total == 499500
    ring = Ring(1)
    ring.nxt = Ring(2)
    ring = ring.nxt
    again = [Ring(i) for i in range(20)]
    assert ring.val == 2 and len(again) == 20


def test_long_chain_is_released() -> None:
    head = build(300000)
    assert head is not None and head.val == 299999
    head = None
    assert head is None


def logged(log: list[str], s: str, v: int) -> int:
    log.append(s)
    return v


def test_next_with_a_default() -> None:
    log: list[str] = []
    it: Iterator[int] = iter([1, 2])
    assert next(it, logged(log, "d", -1)) == 1 and log == ["d"]
    assert next(it) == 2 and next(it, None) is None and next(it, 7) == 7
    raised = False
    try:
        next(it)
    except StopIteration:
        raised = True
    assert raised
    assert next((x for x in [1, 5, 9] if x > 3), 0) == 5 and next((x for x in [1] if x > 3), None) is None


@value_type
@dataclass
class P:
    x: int
    y: int


class H:
    xs: list[P]
    d: dict[int, P]
    n: int

    def __init__(self) -> None:
        self.xs = [P(1, 2)]
        self.d = {0: P(1, 2)}
        self.n = 0

    def idx(self) -> int:
        self.n += 1
        return 0

    def grow(self) -> int:
        for i in range(100):
            self.xs.append(P(i, i))
            self.d[i + 1] = P(i, i)
        return 5


def test_augmented_store_into_a_moved_element() -> None:
    h = H()
    h.xs[h.idx()].x += h.grow()
    assert h.xs[0].x == 6 and h.n == 1
    h.d[h.idx()].y += h.grow()
    assert h.d[0].y == 7 and h.n == 2


class Counted:
    n: int

    def __init__(self) -> None:
        self.n = 0

    def __bool__(self) -> bool:
        self.n += 1
        return True

    @property
    def pair(self) -> tuple[int, int]:
        self.n += 1
        return (self.n, self.n * 10)


def show(*parts: object) -> str:
    return " ".join([str(p) for p in parts])


def test_object_truth_and_spread_once() -> None:
    t = Counted()
    o: object = t
    assert (t.n, not o, t.n) == (0, False, 1)
    assert [t.n, 1 if o else 0, t.n] == [1, 1, 2]
    assert show(*t.pair) == "3 30" and t.n == 3


def test_zip_binds_after_reading_every_item() -> None:
    xs = [1, 2]
    seen: list[int] = []
    for xs[0], y in zip([10, 20], xs):
        seen.append(y)
    assert seen == [1, 2] and xs == [20, 2]


def scaled(b: bool) -> int:
    return -b * 30000 * 30000 * 30000


def floored(i: int) -> int:
    return (-5 // (i % 5 + 1) + 4) * 3


def test_integer_widths() -> None:
    assert scaled(True) == -27000000000000 and [floored(i) for i in range(5)] == [-3, 3, 6, 6, 9]
    assert 9007199254740993 > 9007199254740992.0 and not 9007199254740993 == 9007199254740992.0 and 1 < 2.0


class A:
    def put(self, x: int, acc: list[int] = []) -> int:
        acc.append(x)
        return len(acc)

    add = put


def test_alias_shares_the_default() -> None:
    a = A()
    assert [a.put(1), a.add(2), a.put(3)] == [1, 2, 3]


class Base:
    pass


class MixIn:
    def __post_init__(self) -> None:
        LOG.append("post")


LOG: list[str] = []


@dataclass
class Mixed(Base, MixIn):
    x: int


def test_post_init_of_a_second_base() -> None:
    assert Mixed(1).x == 1 and LOG == ["post"]


class Literal[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


class Box[T: (int, str)]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    @staticmethod
    def make() -> int:
        return 3


def test_names_and_constraints() -> None:
    x: Literal[float] = Literal[float](3.5)
    assert x.v == 3.5 and Box.make() == 3 and Box[str]("a").v == "a"


class Named:
    def name(self) -> str:
        return "named"


class Num:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class Both(Num, Named):
    pass


def replaced(p: Num | int) -> int:
    if isinstance(p, Named):
        p = Num(100)
    if isinstance(p, int):
        return p
    return p.n


def named_member(p: str | int) -> str:
    if isinstance(p, str):
        p = len(p)
    p_as_member = 100
    g: Callable[[], int] = lambda: p + 1
    return f"{p} {p_as_member} {g()}"


def test_isinstance_of_a_union_member() -> None:
    assert [replaced(Both(1)), replaced(Num(2)), replaced(3)] == [100, 2, 3]
    assert named_member("abc") == "3 100 4" and named_member(7) == "7 100 8"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_cursor_is_the_last_owner, test_cursor_is_the_last_owner.__name__)
    registry.add_test_method(test_long_chain_is_released, test_long_chain_is_released.__name__)
    registry.add_test_method(test_next_with_a_default, test_next_with_a_default.__name__)
    registry.add_test_method(test_augmented_store_into_a_moved_element, test_augmented_store_into_a_moved_element.__name__)
    registry.add_test_method(test_object_truth_and_spread_once, test_object_truth_and_spread_once.__name__)
    registry.add_test_method(test_zip_binds_after_reading_every_item, test_zip_binds_after_reading_every_item.__name__)
    registry.add_test_method(test_integer_widths, test_integer_widths.__name__)
    registry.add_test_method(test_alias_shares_the_default, test_alias_shares_the_default.__name__)
    registry.add_test_method(test_post_init_of_a_second_base, test_post_init_of_a_second_base.__name__)
    registry.add_test_method(test_names_and_constraints, test_names_and_constraints.__name__)
    registry.add_test_method(test_isinstance_of_a_union_member, test_isinstance_of_a_union_member.__name__)
