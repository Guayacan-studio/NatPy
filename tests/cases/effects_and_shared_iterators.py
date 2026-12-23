# natpy-test: kind=case expect=run
# summary: a call that returns None as a truth value, an operand or an arm still runs; generators under two names, in
#   comprehensions and next to a display; builtin types and builtin methods as callables; None two tuples deep; builtin
#   exceptions and inherited generic properties in nullable and unpacked slots; the identity of a converted callable
# exercises: 02-runtime-library/tuple.md, 03-semantics/control-flow.md, 03-semantics/functions-and-calls.md, 03-semantics/operators-dunders.md
from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from collections.abc import Callable as Action
from functools import partial
from typing import Optional as Maybe

from test_registry import ITestRegistry

LOG: list[int] = []


def log(x: int) -> None:
    LOG.append(x)


def flag(x: int) -> bool:
    LOG.append(x)
    return x > 5


def test_none_calls_run() -> None:
    LOG.clear()
    yes = True
    no = False
    yes and log(1)
    no and log(2)
    yes or log(3)
    no or yes and log(4)
    yes and flag(9) and log(5)
    flag(1) or flag(2) or log(6)
    assert LOG == [1, 4, 9, 5, 1, 2, 6]
    LOG.clear()
    r = yes and log(7)
    q = log(8) or 5
    w = 3 if yes else log(9)
    v = log(10) if yes else 3
    assert r is None and q == 5 and w == 3 and v is None
    if log(11) or yes:
        LOG.append(0)
    if not log(12):
        LOG.append(0)
    while log(13):
        pass
    assert not log(14) and not bool(log(15)) and LOG == [7, 8, 10, 11, 0, 12, 0, 13, 14, 15]
    seen: set[int] = set()
    assert [x for x in [1, 2, 1, 3, 2] if not (x in seen or seen.add(x))] == [1, 2, 3]


def nums(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def length(it: Iterator[int] | None) -> int:
    return len(list(it or []))


def test_shared_generators() -> None:
    g = nums(5)
    h = g
    f: Callable[[], int] = lambda: next(h, -1)
    assert next(g) == 0 and f() == 1 and next(g) == 2 and list(h) == [3, 4]
    gens = [nums(k) for k in (2, 3)]
    by_size = {k: nums(k) for k in (1, 2)}
    assert next(gens[1]) == 0 and sum(gens[1]) == 3 and list(gens[0]) == [0, 1] and list(by_size[2]) == [0, 1]
    assert length(None) == 0 and length(nums(3)) == 3


class Maker[V]:
    make: Callable[[], V]

    def __init__(self, make: Callable[[], V]) -> None:
        self.make = make


def fill(f: Callable[[], list[int]]) -> list[int]:
    return f()


def made[V](f: Callable[[], V]) -> V:
    return f()


def test_builtins_as_callables() -> None:
    xs: list[int] = made(list)
    xs.append(made(int))
    assert xs == [0]
    d: Callable[[], dict[str, int]] = dict
    assert fill(list) == [] and d() == {} and Maker(int).make() == 0 and Maker(str).make() == ""
    assert (int(), float(), bool(), str()) == (0, 0.0, False, "")
    order = [2, 3, 1]
    assert sorted([3, 1, 2], key=order.index) == [2, 3, 1] and sorted("bca", key="cab".index) == ["c", "a", "b"]
    assert list(map("abc".find, "cz")) == [2, -1] and list(map({"q": 1}.get, ["x", "q"])) == [None, 1]


def described(e: Exception | None) -> str:
    return "none" if e is None else str(e)


class Cell[T]:
    _v: T

    def __init__(self, v: T) -> None:
        self._v = v

    @property
    def value(self) -> T:
        return self._v


class Items(Cell[list[int]]):
    def copied(self) -> list[int]:
        return [*self.value]


class Animal:
    def name(self) -> str:
        return "animal"


class Dog(Animal):
    def name(self) -> str:
        return "dog"


class Source[T]:
    def one(self) -> T | None:
        return None


class Repeat[T](Source[T]):
    x: T

    def __init__(self, x: T) -> None:
        self.x = x

    def one(self) -> T | None:
        return self.x


def named(s: Source[Animal]) -> str:
    x = s.one()
    return x.name() if x is not None else "none"


def size(xs: list[int]) -> int:
    return len(xs)


def test_types_that_reach_their_slot() -> None:
    out: list[str] = []
    dogs = Repeat[Dog](Dog())
    sizes: list[int] = []
    for xs in ([], [3], [1, 2]):
        sizes.append(size(xs))
    assert named(dogs) == "dog" and named(Repeat[Dog](Dog())) == "dog" and sizes == [0, 1, 2]
    assert [size(xs) for xs in ([1], [], [2, 3])] == [1, 0, 2]
    for name, (lo, hi) in (("a", (1, None)), ("b", (1, 2))):
        out.append(f"{name}{lo}{hi}")
    assert out == ["a1None", "b12"] and Items([1, 2]).copied() == [1, 2]
    try:
        raise ValueError("bad")
    except ValueError as e:
        out.append(described(e))
    assert out[-1] == "bad" and described(KeyError("k")) == "'k'" and described(None) == "none"


class Heard:
    def on(self, s: str) -> None:
        LOG.append(len(s))


def run(action: Action[[], None], times: Maybe[int] = None) -> int:
    action()
    return times or 1


def test_renamed_special_forms() -> None:
    f: Action[[int], int] = lambda v: v + 1
    assert run(LOG.clear) == 1 and run(LOG.clear, 3) == 3 and f(1) == 2


def described_size(xs: Sequence[str | None] | None = None) -> str:
    return "none" if xs is None else str(len(xs))


def doubled(n: int) -> int:
    return n * 2


def test_functions_in_variables() -> None:
    f = described_size
    g = doubled
    kept = partial(doubled, (w := 4))
    assert f(["a", None]) == "2" and f(None) == "none" and g(3) == 6 and g == doubled and kept() == 8 and w == 4
    assert [g, doubled][0](1) == 2 and sorted([3, 1], key=g) == [1, 3] and not bool(None)


def test_converted_callables_stay_themselves() -> None:
    h = Heard()
    a: Callable[[str], object | None] = h.on
    b: Callable[[str], object | None] = h.on
    listeners = [a]
    listeners.remove(b)
    LOG.clear()
    assert a == b and listeners == [] and a("four") is None and LOG == [4]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_none_calls_run, test_none_calls_run.__name__)
    registry.add_test_method(test_shared_generators, test_shared_generators.__name__)
    registry.add_test_method(test_builtins_as_callables, test_builtins_as_callables.__name__)
    registry.add_test_method(test_types_that_reach_their_slot, test_types_that_reach_their_slot.__name__)
    registry.add_test_method(test_renamed_special_forms, test_renamed_special_forms.__name__)
    registry.add_test_method(test_functions_in_variables, test_functions_in_variables.__name__)
    registry.add_test_method(test_converted_callables_stay_themselves, test_converted_callables_stay_themselves.__name__)
