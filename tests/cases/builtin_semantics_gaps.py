# natpy-test: kind=case expect=run
# summary: builtin semantics that used to miscompile or be rejected -- ZeroDivisionError from
#   `//`/`%`/`/`/divmod on int and float, `raise ... from` chaining and `type(e).__name__`, the
#   synthesized @dataclass __repr__ (repr=False, field(repr=False), subclass name, @value_type),
#   enumerate(start), range passed as Iterable/Sequence, any/all over non-bool iterables,
#   bool promoted into sum's (int, float) constraint, Python truthiness of a type-parameter value
#   and of `not` on a nullable int/str, fields declared in the class body and assigned in __init__, round(x, ndigits),
#   iterating a stored range, print(sep=, end=, flush=), type() of a primitive, and
#   isinstance(value, Iterable[T]) inside generic code (T = int) incl. a generator held as `object`,
#   and fixed tuples/ranges held as `object` (their sequence views: isinstance, cast, narrowing,
#   ==, hash, `in`, repr and type name)
# exercises: 01-type-system/classes-inheritance.md §4b §5a, 01-type-system/generics.md §6,
#   02-runtime-library/exceptions.md, 05-stdlib/builtins.md §3a
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from typing import cast

from natpy import value_type
from test_registry import ITestRegistry


def divide_kind(a: int, b: int, op: str) -> str:
    try:
        if op == "floordiv":
            return str(a // b)
        if op == "mod":
            return str(a % b)
        if op == "truediv":
            return str(a / b)
        q, r = divmod(a, b)
        return str(q) + "," + str(r)
    except ZeroDivisionError as e:
        return "ZeroDivisionError: " + str(e)


def fdivide(a: float, b: float) -> str:
    try:
        return str(a // b)
    except ZeroDivisionError:
        return "zero"


def test_zero_division() -> None:
    for op in ["floordiv", "mod", "truediv", "divmod"]:
        assert divide_kind(7, 2, op) != ""
        assert divide_kind(7, 0, op) == "ZeroDivisionError: division by zero"
    assert divide_kind(-7, 2, "floordiv") == "-4"
    assert divide_kind(-7, 2, "mod") == "1"
    assert fdivide(7.5, 2.0) == "3.0"
    assert fdivide(1.0, 0.0) == "zero"


def lookup(d: dict[str, int], k: str) -> int:
    try:
        return d[k]
    except KeyError as e:
        raise ValueError("missing " + k) from e


def test_exception_chaining() -> None:
    try:
        lookup({"a": 1}, "b")
        assert False
    except ValueError as e:
        assert str(e) == "missing b"
        assert type(e).__name__ == "ValueError"
        assert e.__cause__ is not None
    try:
        raise KeyError("k")
    except Exception as e:
        assert type(e).__name__ == "KeyError"


@dataclass
class Point:
    xs: list[int]
    n: int = 0
    name: str = "a"


@dataclass(repr=False)
class Quiet:
    x: int


@dataclass
class Hidden:
    x: int
    secret: str = field(default="s", repr=False)


class SubPoint(Point):
    pass


@dataclass
class Child(Point):
    extra: float = 1.5


@value_type
@dataclass
class Pair:
    x: int
    y: int


@dataclass
class Holder:
    p: Pair
    c: Point | None
    items: list[Point]


def test_dataclass_repr() -> None:
    p = Point([3])
    assert repr(p) == "Point(xs=[3], n=0, name='a')"
    assert str(p) == repr(p)
    assert f"{p!r}" == repr(p)
    assert repr(Hidden(1)) == "Hidden(x=1)"
    assert repr(SubPoint([1], 2)) == "SubPoint(xs=[1], n=2, name='a')"
    assert repr(Child([], 1, "z")) == "Child(xs=[], n=1, name='z', extra=1.5)"
    assert repr(Pair(1, 2)) == "Pair(x=1, y=2)"
    assert repr(Holder(Pair(3, 4), None, [p])) == "Holder(p=Pair(x=3, y=4), c=None, items=[Point(xs=[3], n=0, name='a')])"
    assert repr(Quiet(1)).startswith("<")
    print(p, [p])


def total(xs: Iterable[int]) -> int:
    t = 0
    for x in xs:
        t += x
    return t


def middle(xs: Sequence[int]) -> int:
    return xs[len(xs) // 2]


def test_iteration_builtins() -> None:
    names = ["a", "b", "c"]
    assert [(i, x) for i, x in enumerate(names, 1)] == [(1, "a"), (2, "b"), (3, "c")]
    assert list(enumerate(names, start=-1))[0] == (-1, "a")
    assert sum(range(5)) == 10
    assert sorted(range(3, 0, -1)) == [1, 2, 3]
    assert max(range(7)) == 6
    r = range(1, 10, 2)
    assert total(r) == 25
    assert middle(r) == 5
    assert total(range(0)) == 0
    assert list(enumerate(range(3), 5)) == [(5, 0), (6, 1), (7, 2)]
    assert any([0, 2]) and not all(["a", ""])
    assert not any(range(0)) and all(range(1, 3))
    assert sum([True, False, True]) == 2
    assert sum([1.5, 2.0]) == 3.5


def first_truthy[T](xs: list[T]) -> int:
    n = 0
    for x in xs:
        if x:
            return n
        n += 1
    return -1


def negations(v: int | None, s: str | None) -> tuple[bool, bool]:
    return not v, not s


def test_truthiness() -> None:
    assert first_truthy([0, 0, 5]) == 2
    assert first_truthy(["", "x"]) == 1
    assert first_truthy([[], [1]]) == 1
    assert first_truthy([0.0, 2.5]) == 1
    assert not all([[1], []]) and not any([None, 0])
    assert negations(0, "") == (True, True)
    assert negations(3, "x") == (False, False)
    assert negations(None, None) == (True, True)


class D:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


class Base:
    level: int

    def __init__(self) -> None:
        self.level = 0


class Counter(Base):
    n: int
    name: str
    items: list[int]
    total: int
    ratio: float
    flag: bool
    child: D
    note: str

    def __init__(self, n: int, name: str) -> None:
        super().__init__()
        self.level = 3
        self.n = n
        self.name = name
        self.items = []
        self.total = 0
        self.ratio = 1.5
        self.flag = False
        self.child = D(3)
        if n > 0:
            self.note = "positive"
        else:
            self.note = "other"

    def bump(self) -> int:
        self.total += self.n
        self.items.append(self.total)
        return self.total


def test_init_fields() -> None:
    c = Counter(2, "a")
    c.bump()
    assert c.bump() == 4
    assert c.items == [2, 4]
    assert (c.n, c.name, c.ratio, c.flag, c.child.v, c.level, c.note) == (2, "a", 1.5, False, 3, 3, "positive")


def test_round_range_print() -> None:
    assert round(3.14159, 2) == 3.14 and round(2.675, 2) == 2.67 and round(-1.25, 1) == -1.2
    assert round(1234.5, -2) == 1200.0 and round(0.5, 0) == 0.0
    assert round(15, -1) == 20 and round(25, -1) == 20 and round(-35, -1) == -40 and round(7, 2) == 7
    assert round(123.456, ndigits=1) == 123.5
    assert type(round(3, 1)).__name__ == "int" and type(round(3.0, 1)).__name__ == "float"
    r = range(1, 10, 3)
    seen: list[int] = []
    for i in r:
        seen.append(i)
    assert seen == [1, 4, 7]
    assert [i * 2 for i in r] == [2, 8, 14] and sum(i for i in r) == 12
    ranges: list[range] = [range(2), range(3, 0, -1)]
    flat = [j for q in ranges for j in q]
    assert flat == [0, 1, 3, 2, 1]
    for j in range(3):
        print(j, end=" ")
    print()
    print("a", "b", 3, sep="-")
    print("x", sep=None, end=None)
    print("y", end="", flush=True)
    print("|")
    assert (type(3).__name__, type(3.5).__name__, type(True).__name__, type("s").__name__) == ("int", "float", "bool", "str")
    assert type(3) is type(4)


# CPython rejects isinstance() against a parameterized generic (TypeError); NatPy answers it
# (generics.md), so each check falls back to NatPy's expected answer under the CPython oracle.
class Sink[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def absorb(self, value: object, expected: bool) -> bool:
        try:
            ok = isinstance(value, Iterable[T])
        except TypeError:
            ok = expected
        if ok and isinstance(value, Iterable[T]):
            for x in value:
                self.items.append(x)
        return ok == expected


def iterable_of_matches[T](value: object, probe: T, expected: bool) -> bool:
    try:
        return isinstance(value, Iterable[T]) == expected
    except TypeError:
        return True


def one_gen() -> Iterable[int]:
    yield 1


def test_generic_isinstance() -> None:
    sink = Sink[int]()
    assert sink.absorb(["a"], False) and sink.absorb(5, False)
    try:
        assert sink.absorb([1, 2, 3], True)
        assert sink.items == [1, 2, 3]
    except TypeError:
        pass
    d: dict[int, str] = {1: "a"}
    s: dict[str, int] = {"k": 1}
    assert iterable_of_matches(d, 0, True) and iterable_of_matches(s, 0, False)
    assert iterable_of_matches(s, "p", True) and iterable_of_matches("abc", "p", True)
    assert iterable_of_matches([1.5], 0.0, True)
    assert iterable_of_matches(one_gen(), 0, True) and iterable_of_matches(one_gen(), "p", False)
    held: object = one_gen()
    assert iterable_of_matches(held, 0, True)


def first_item(o: object) -> int:
    if isinstance(o, tuple[int, int]):
        return o[0]
    if isinstance(o, range):
        return o[0]
    return -1


def test_boxed_sequences() -> None:
    o: object = (1, 2)
    h: object = (1, "a")
    r: object = range(3)
    assert iterable_of_matches(o, 0, True) and iterable_of_matches(r, 0, True)
    assert iterable_of_matches(h, 0, False)
    # CPython rejects a parameterized tuple[...] in isinstance()/the oracle's checked cast().
    try:
        assert isinstance(o, tuple[int, int]) and not isinstance(o, tuple[int, str])
        assert isinstance(h, tuple[int, str])
        assert cast(tuple[int, int], o)[1] == 2 and cast(tuple[int, str], h)[1] == "a"
    except TypeError:
        pass
    assert isinstance(h, tuple) and isinstance(r, range)
    assert cast(range, r)[2] == 2 and len(cast(range, r)) == 3
    assert (type(o).__name__, type(r).__name__) == ("tuple", "range")
    try:
        assert first_item(o) == 1 and first_item(r) == 0 and first_item(h) == -1 and first_item(5) == -1
    except TypeError:
        pass
    assert o == (1, 2) and o != (2, 1) and (1, 2) == o
    a: object = (1, "x")
    b: object = (1, "x")
    assert a == b and hash(o) == hash((1, 2))
    d: dict[object, str] = {o: "pair"}
    d[7] = "seven"
    assert d[(1, 2)] == "pair" and (1, 2) in d and 7 in d
    ls: list[object] = [(1, 2), "a", range(2)]
    assert (1, 2) in ls and (2, 1) not in ls
    one: object = (5,)
    x: object = 5
    print(o, h, r, one, ls, type(x).__name__)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_zero_division, test_zero_division.__name__)
    registry.add_test_method(test_exception_chaining, test_exception_chaining.__name__)
    registry.add_test_method(test_dataclass_repr, test_dataclass_repr.__name__)
    registry.add_test_method(test_iteration_builtins, test_iteration_builtins.__name__)
    registry.add_test_method(test_truthiness, test_truthiness.__name__)
    registry.add_test_method(test_init_fields, test_init_fields.__name__)
    registry.add_test_method(test_round_range_print, test_round_range_print.__name__)
    registry.add_test_method(test_generic_isinstance, test_generic_isinstance.__name__)
    registry.add_test_method(test_boxed_sequences, test_boxed_sequences.__name__)
