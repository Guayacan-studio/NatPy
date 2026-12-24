# natpy-test: kind=case expect=run
# summary: isinstance(x, (int, float)) keeps the value it tests, int-or-float operands in every arithmetic place, user
#   mappings (pop, in, KeyError), next() and rebinding of generator variables, dict.get as a key, lambdas whose body
#   binds a type parameter, method values with defaulted parameters, containers that contain themselves, comparison
#   dunders called by name
# exercises: 01-type-system/runtime-type-info.md, 02-runtime-library/collections.md, 03-semantics/control-flow.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

import math
from collections.abc import Callable, Iterator, MutableMapping
from dataclasses import dataclass, field

from test_registry import ITestRegistry


def show(o: object) -> str:
    return str(o) if isinstance(o, (int, float)) else "?"


def plus_half(o: object) -> float:
    if isinstance(o, (int, float)):
        return o + 0.5
    return 0.0


def test_isinstance_number_keeps_the_value() -> None:
    assert [show(2), show(True), show(2.5), show("x"), show(9007199254740993)] == ["2", "True", "2.5", "?", "9007199254740993"]
    assert plus_half(2) == 2.5 and plus_half(0.25) == 0.75 and plus_half("s") == 0.0


def test_int_or_float_operands() -> None:
    c = True
    a = 2
    b = 1.5
    s = 0.5
    s += a if c else b
    assert s == 2.5 and -(b if c else a) == -1.5 and math.sqrt(a if c else b) == math.sqrt(2)
    assert int(b or a) == 1 and float(a or b) == 2.0 and divmod(b if c else a, 1.0) == (1.0, 0.5)
    y = b if c else a
    assert y + 1.0 == 2.5 and sum([1.5, 2]) == 3.5
    doubled: list[float] = []
    for v in (1, 2.5):
        doubled.append(v * 2)
    assert doubled == [2.0, 5.0]


class Headers(MutableMapping[str, str]):
    d: dict[str, str]

    def __init__(self) -> None:
        self.d = {}

    def __getitem__(self, k: str) -> str:
        return self.d[k.lower()]

    def __setitem__(self, k: str, v: str) -> None:
        self.d[k.lower()] = v

    def __delitem__(self, k: str) -> None:
        del self.d[k.lower()]

    def __iter__(self) -> Iterator[str]:
        return iter(sorted(self.d))

    def __len__(self) -> int:
        return len(self.d)


def test_user_mapping() -> None:
    h = Headers()
    h["Content-Type"] = "text"
    assert "Content-Type" in h and "content-type" in h and "x" not in h
    raised = False
    try:
        h.pop("x")
    except KeyError:
        raised = True
    assert raised and h.pop("x", None) is None and h.pop("CONTENT-type") == "text" and len(h) == 0


def items(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def test_iterator_variables() -> None:
    h = (x for x in range(3))
    assert next(h) == 0 and next(h) == 1 and list(h) == [2]
    cur = items(4)
    cur = (v + 1 for v in cur)
    assert list(cur) == [1, 2, 3, 4]


class Votes:
    counts: dict[str, int]

    def __init__(self) -> None:
        self.counts = {"x": 3, "y": 1}

    def best(self) -> str:
        return max(self.counts, key=self.counts.get)


class Adder:
    def add(self, a: int, b: int = 3) -> int:
        return a + b


def call(f: Callable[[int], int]) -> int:
    return f(1)


class Opt[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def bind[U](self, f: Callable[[T], Opt[U]]) -> Opt[U]:
        return f(self.v)


def test_callables() -> None:
    d = {"a": 2, "b": 0, "c": 1}
    names = ["a", "b", "c"]
    names.sort(key=d.get, reverse=True)
    assert sorted(d, key=d.get) == ["b", "c", "a"] and names == ["a", "c", "b"] and Votes().best() == "x"
    get: Callable[[str], int | None] = d.get
    adder = Adder()
    assert get("a") == 2 and get("z") is None and call(adder.add) == 4
    assert Opt(3).bind(lambda x: Opt(str(x) + "!")).v == "3!"


@dataclass
class Tree:
    kids: list[Tree] = field(default_factory=list)


def test_repr_of_what_contains_itself() -> None:
    t = Tree()
    t.kids.append(t)
    assert repr(t) == "Tree(kids=[...])"
    xs: list[object] = [1]
    xs.append(xs)
    assert repr(xs) == "[1, [...]]" and repr([[1], [1]]) == "[[1], [1]]"


class Rank:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __lt__(self, o: Rank) -> bool:
        return self.n < o.n

    def same(self, o: Rank) -> bool:
        return self.n == o.n

    def __gt__(self, o: Rank) -> bool:
        return not (self.__lt__(o) or self.same(o))


def test_dunders_called_by_name() -> None:
    lo = Rank(1)
    hi = Rank(2)
    off = False
    assert not lo > hi and hi > lo and not lo > lo and not (off and (lo.__lt__(hi) or lo.same(hi)))


class Doubler:
    def m(self, x: int) -> int:
        return x * 2


class SuperInClosures(Doubler):
    def m(self, x: int) -> int:
        return sum([super().m(y) for y in (x, 1)])


def test_lambdas_and_nested_generators() -> None:
    k: Callable[[int], int] = lambda x, /: x + 1
    assert k(3) == 4 and SuperInClosures().m(4) == 10
    a = [0, 1]
    b = [0, 2]
    assert any(x == y for x in a for y in b) and not all(x == y for x in a for y in b)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_isinstance_number_keeps_the_value, test_isinstance_number_keeps_the_value.__name__)
    registry.add_test_method(test_int_or_float_operands, test_int_or_float_operands.__name__)
    registry.add_test_method(test_user_mapping, test_user_mapping.__name__)
    registry.add_test_method(test_iterator_variables, test_iterator_variables.__name__)
    registry.add_test_method(test_callables, test_callables.__name__)
    registry.add_test_method(test_repr_of_what_contains_itself, test_repr_of_what_contains_itself.__name__)
    registry.add_test_method(test_dunders_called_by_name, test_dunders_called_by_name.__name__)
    registry.add_test_method(test_lambdas_and_nested_generators, test_lambdas_and_nested_generators.__name__)
