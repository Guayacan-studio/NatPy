# natpy-test: kind=case expect=run
# summary: conditions and receivers written as conditional expressions, targets read between two stores of a name,
#   reversed() over a list that changes, generators of a value type that outlive it, self as a truth value, operand and
#   walrus value, min/max over a class and its subclass, operands that wait in a temporary (borrowed, given up or held)
# exercises: 03-semantics/control-flow.md, 04-compiler-internals/store-effects.md, 03-semantics/operators-dunders.md
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import final

from natpy import value_type

from test_registry import ITestRegistry


def pick(a: bool, b: bool, c: bool) -> str:
    return "x" if (a if b else c) else "y"


def test_condition_of_a_condition() -> None:
    assert [pick(True, True, False), pick(False, True, True), pick(True, False, False), pick(False, False, True)] == ["x", "y", "y", "x"]


class Holder:
    xs: list[int]

    def __init__(self) -> None:
        self.xs = [i for i in range(100)]

    def reset(self) -> int:
        self.xs = [i * 1000 for i in range(100)]
        return 1


class Node:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def __lt__(self, o: Node) -> bool:
        return self.x < o.x

    def __neg__(self) -> Node:
        return Node(-self.x)

    def flip(self) -> Node:
        return -self

    def both(self) -> int:
        cur = Node(1)
        return cur.x * 10 + (cur := self).x + cur.x


class Leaf(Node):
    def smaller(self, o: Node) -> int:
        return min(self, o).x


def bump(o: Node, fresh: bool) -> int:
    (o if not fresh else Node(3)).x = 5
    return o.x


def test_conditional_receiver() -> None:
    h = Holder()
    ys = [0, 0, 0]
    old = h.xs
    (h.xs if len(ys) == 3 else ys)[h.reset()] = 7
    assert h.xs[1] == 1000 and old[1] == 7
    n = Node(1)
    assert bump(n, True) == 1 and bump(n, False) == 5


def test_target_read_between_two_stores() -> None:
    a = [0, 1, 2, 3]
    i = 0
    i, a[i], i = 1, 9, 2
    assert i == 2 and a == [0, 9, 2, 3]


def test_reversed_reads_the_list_as_it_goes() -> None:
    xs = [1, 2, 3, 4]
    out: list[int] = []
    for x in reversed(xs):
        out.append(x)
        if len(xs) > 2:
            xs.pop(0)
    assert out == [4, 4, 4, 3]
    ys = [1, 2, 3]
    r = reversed(ys)
    ys[0] = 100
    assert list(r) == [3, 2, 100] and [y for y in reversed(ys)] == [3, 2, 100]


@value_type
@dataclass(frozen=True)
class Span:
    lo: int
    hi: int
    name: str = "s"

    def size(self) -> int:
        return self.hi - self.lo

    def steps(self, by: int = 1, *, scale: int = 1, tag: str = "") -> Iterator[str]:
        f = lambda v: v * scale + self.size()
        i = self.lo
        while i < self.hi:
            yield f"{self.name}{tag}{f(i)}"
            i += by

    def __iter__(self) -> Iterator[int]:
        for i in range(self.lo, self.hi):
            yield i


class Doc:
    span: Span

    def __init__(self, a: int, b: int) -> None:
        self.span = Span(a, b)


def steps_of_a_temporary() -> Iterator[str]:
    return Doc(3, 6).span.steps(2, tag="t")


def test_generator_outlives_its_value() -> None:
    a = steps_of_a_temporary()
    held = iter(range(5, 8))
    docs = [Doc(i, i + 1) for i in range(50)]
    assert list(a) == ["st6", "st8"] and len(docs) == 50
    assert next(held) == 5 and list(held) == [6, 7]
    assert [x for x in Doc(1, 4).span] == [1, 2, 3]


class Stack:
    a: list[int]

    def __init__(self, a: list[int]) -> None:
        self.a = a

    def __len__(self) -> int:
        return len(self.a)

    def drain(self) -> int:
        n = 0
        while self:
            n += self.a.pop()
        if not self:
            n += 100
        return n + (1 if self else 2)


def test_self_as_a_value() -> None:
    assert Stack([1, 2]).drain() == 105
    assert Node(2).flip().x == -2 and Node(5).both() == 20
    assert Leaf(3).smaller(Node(2)) == 2
    least: Node = min(Leaf(1), Node(2))
    assert least.x == 1 and abs(True) == 1


def test_get_with_a_default_in_a_comprehension() -> None:
    d = {1: 10}
    out = [3]
    out += [d.get(k, 0) for k in [1, 2]]
    assert out == [3, 10, 0] and min([d.get(k, 0) for k in [1, 2]] or [4]) == 0


def test_walrus_in_an_assert_message() -> None:
    s = "a"
    assert len(s) == 1, (s := "k")
    assert s == "a"


@final
class Part:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def plus(self, k: int) -> int:
        return self.n + k


def weigh(p: Part, k: int) -> int:
    return p.n * 10 + k


def keep(p: Part, q: Part, log: list[Part]) -> int:
    log.append(p)
    log.append(q)
    return p.n + q.n


@final
class Rig:
    part: Part
    spare: Part | None
    log: list[Part]
    calls: int

    def __init__(self) -> None:
        self.part = Part(1)
        self.spare = Part(2)
        self.log = []
        self.calls = 0

    def tick(self) -> int:
        self.calls += 1
        return self.calls

    def make(self) -> Part:
        return Part(self.tick())


def test_temporaries_of_operands() -> None:
    rig = Rig()
    # A field lent to a borrowed parameter and to a method, given up to owning ones, and compared.
    assert [weigh(rig.part, rig.tick()), rig.part.plus(rig.tick())] == [11, 3]
    assert [keep(rig.part, rig.make(), rig.log), keep(rig.make(), rig.make(), rig.log)] == [4, 9]
    assert [p.n for p in rig.log] == [1, 3, 4, 5] and rig.log[0] is rig.part
    if rig.spare is not None:
        assert (weigh(rig.spare, rig.tick()), rig.spare.plus(rig.tick()), rig.spare is rig.make()) == (26, 9, False)
    assert (rig.part is rig.make(), rig.part in [rig.make(), rig.part]) == (False, True)


def note(log: list[str], s: str) -> str:
    log.append(s)
    return s


def test_temporaries_read_more_than_once() -> None:
    log: list[str] = []
    assert "{0}{1}{0}".format(note(log, "x"), note(log, "y")) == "xyx"
    assert (note(log, "a"), [note(log, "b")], note(log, "c")) == ("a", ["b"], "c")
    first, second = (note(log, "l"), note(log, "r"))
    second, first = first, second
    assert first + second == "rl" and log == ["x", "y", "a", "b", "c", "l", "r"]


def returned_through_finally(x: Part) -> Part:
    p = x
    try:
        return p
    finally:
        x.n += 1


def chosen(x: Part | None, other: Part) -> Part:
    y = x
    if y is None:
        return other
    return y


def test_returned_locals() -> None:
    assert returned_through_finally(Part(6)).n == 7
    assert [chosen(None, Part(4)).n, chosen(Part(5), Part(4)).n] == [4, 5]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_condition_of_a_condition, test_condition_of_a_condition.__name__)
    registry.add_test_method(test_conditional_receiver, test_conditional_receiver.__name__)
    registry.add_test_method(test_target_read_between_two_stores, test_target_read_between_two_stores.__name__)
    registry.add_test_method(test_reversed_reads_the_list_as_it_goes, test_reversed_reads_the_list_as_it_goes.__name__)
    registry.add_test_method(test_generator_outlives_its_value, test_generator_outlives_its_value.__name__)
    registry.add_test_method(test_self_as_a_value, test_self_as_a_value.__name__)
    registry.add_test_method(test_get_with_a_default_in_a_comprehension, test_get_with_a_default_in_a_comprehension.__name__)
    registry.add_test_method(test_walrus_in_an_assert_message, test_walrus_in_an_assert_message.__name__)
    registry.add_test_method(test_temporaries_of_operands, test_temporaries_of_operands.__name__)
    registry.add_test_method(test_temporaries_read_more_than_once, test_temporaries_read_more_than_once.__name__)
    registry.add_test_method(test_returned_locals, test_returned_locals.__name__)
