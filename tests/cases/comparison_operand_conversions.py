# natpy-test: kind=case expect=run
# summary: each pair of a comparison chain converts its operands on its own (`1 < 2 in xs` boxes the 2 only for the
#   `in`), containers of different element types compare by value, and `==` against None works for a value that
#   cannot be None, inside a chain and in a generic body too.
# exercises: 03-semantics/operators-dunders.md, 04-compiler-internals/conversion-ir.md

from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


class P:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __eq__(self, o: object) -> bool:
        return isinstance(o, P) and self.n == o.n

    def __hash__(self) -> int:
        return self.n


class Q(P):
    pass


class Plain:
    def __init__(self) -> None:
        pass

    def equals_none(self) -> bool:
        return self == None or None == self


class Scale:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __lt__(self, o: int) -> bool:
        return self.n < o

    def __gt__(self, o: int) -> bool:
        return self.n > o


@value_type
@dataclass
class V:
    x: int


class Wild:
    def __init__(self) -> None:
        pass

    def __eq__(self, o: object | None) -> bool:
        return o is None

    def __hash__(self) -> int:
        return 1


class Holder:
    def __contains__(self, o: P | None) -> bool:
        return o is not None and o.n == 1


def wild_is_none(w: Wild | None) -> bool:
    return w == None


def plain_is_none(p: Plain | None) -> bool:
    return p == None


def text_is_none(s: str | None) -> bool:
    return s == None


def probe(n: int | None, xs: list[object]) -> bool:
    return n in xs


def is_nothing[T](a: T) -> bool:
    return a == None


def noted(log: list[str], name: str, value: int) -> int:
    log.append(name)
    return value


def make(log: list[str]) -> Plain:
    log.append("make")
    return Plain()


def test_chain_operands_convert_per_pair() -> None:
    xs: list[object] = [2, "z"]
    keys: dict[object, int] = {2: 1}
    log: list[str] = []
    print(noted(log, "a", 1) < noted(log, "b", 2) in xs, log)
    print(1 < 2 in keys, 2 in xs != None, "z" == "z" in xs, 3 > 1 in xs)
    p = P(1)
    q = Q(1)
    print(p == q == p, q == p != q)
    a = Scale(1)
    b = Scale(9)
    print(a < 3 < b, a < 3 > 2 < b, a < 3 < 4)
    n: int | None = None
    print(1 < 2 != n, "a" == "a" in "abc")


def test_containers_by_value() -> None:
    ints: list[int] = [1, 2]
    floats: list[float] = [1.0, 2.0]
    objects: list[object] = [1, 2]
    print(ints == floats == objects, ints == objects == ints, ints < floats <= floats)
    t = (1, 2)
    print(t == (1.0, 2.0) == t, (1, 2) < (1, 3) < (2.5, 0))
    some: set[int] = {1}
    more: frozenset[int] = frozenset({1, 2})
    print(some < more, some == more, some <= more != some)


def test_equality_with_none() -> None:
    p = P(1)
    xs: list[int] = [1]
    o: object = 3
    s = "a"
    print(p == None, xs != None, None == p, o == None, s != None, None == s)
    print((1, 2) == None, V(1) == None, [1] == None, None == None, Plain().equals_none())
    print(is_nothing(3), is_nothing(p), is_nothing(xs))
    log: list[str] = []
    print(make(log) == None, make(log) != None != 3, len(log))
    q: P | None = p
    print(q == None, q == p == None)
    if q is not None:
        print(q == None, q != None)


def test_none_through_eq_and_contains() -> None:
    w = Wild()
    m: Wild | None = w
    print(w == None, w != None, None == w, wild_is_none(m), wild_is_none(None))
    print(plain_is_none(Plain()), plain_is_none(None), text_is_none("a"), text_is_none(None))
    print(Q(1) in Holder(), P(1) in Holder())
    n: list[object] = [2, "z"]
    print(probe(None, n), probe(2, n))


def test_displays_take_the_operand_type() -> None:
    floats: list[float] = [1.5]
    print(floats + [3.0], len(floats + [3]))
    objects: set[object] = {1}
    objects |= {"a"}
    print(len(objects), len(objects | {2}))
    print(len([P(1)] + [Q(2)]))
    halves: list[float] = [x for x in [1, 2]]
    print(halves[0] / 2)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_chain_operands_convert_per_pair, test_chain_operands_convert_per_pair.__name__)
    registry.add_test_method(test_containers_by_value, test_containers_by_value.__name__)
    registry.add_test_method(test_equality_with_none, test_equality_with_none.__name__)
    registry.add_test_method(test_none_through_eq_and_contains, test_none_through_eq_and_contains.__name__)
    registry.add_test_method(test_displays_take_the_operand_type, test_displays_take_the_operand_type.__name__)
