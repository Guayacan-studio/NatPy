# natpy-test: kind=case expect=run
# summary: a list or tuple display that a loop, an unpacking, `len`, `sum`, `min`, `max`, `any` or `all` uses up at once
#   builds no list: the items are evaluated in order before the first use, an item that raises stops there, handles live
#   through the loop, a body may rebind, store or capture the target and change what the items were read from, in a
#   generator too; the first of equals wins, a user's `__lt__` and `__bool__` run as over a list
# exercises: control-flow.md, tuple.md, collections.md
from __future__ import annotations

import asyncio
from functools import partial
from typing import Callable, Iterator

from test_registry import ITestRegistry


class Trace:
    log: list[str]

    def __init__(self) -> None:
        self.log = []

    def at(self, name: str, value: int) -> int:
        self.log.append(name)
        if value < 0:
            raise ValueError(name)
        return value

    def take(self) -> str:
        text = " ".join(self.log)
        self.log.clear()
        return text


class Animal:
    name: str
    fed: int

    def __init__(self, name: str) -> None:
        self.name = name
        self.fed = 0

    def feed(self) -> None:
        self.fed += 1

    def __lt__(self, other: Animal) -> bool:
        return self.fed < other.fed

    def __bool__(self) -> bool:
        return self.fed > 0


class Dog(Animal):
    def feed(self) -> None:
        self.fed += 2


def times(a: int, b: int) -> int:
    return a * b


def each_once(a: int, b: int) -> Iterator[int]:
    for t in [a, b, a + b]:
        yield t
    for s in ["x", "yy"]:
        yield len(s)


def test_loops() -> None:
    trace = Trace()
    for t in [trace.at("a", 1), trace.at("b", 2), 7]:
        trace.log.append(str(t))
    assert trace.take() == "a b 1 2 7"
    try:
        for t in [trace.at("a", 1), trace.at("b", -2), trace.at("c", 3)]:
            trace.log.append("body")
        assert False
    except ValueError as e:
        assert str(e) == "b" and trace.take() == "a b"
    a = 1
    b = 2
    seen: list[int] = []
    for t in [a, b, a + b]:
        a = 100
        b = 200
        seen.append(t)
        t = 0
        seen.append(t)
    assert seen == [1, 0, 2, 0, 3, 0]
    x = 9
    for x in [x + 1, x + 2]:
        if x == 10:
            continue
        break
    else:
        assert False
    assert x == 11
    for f in [1, 2.5]:
        print(f / 2)
    for o in [1, "two", None]:
        print(o)
    assert list(each_once(3, 4)) == [3, 4, 7, 1, 2]


def test_loops_over_objects() -> None:
    cat = Animal("cat")
    dog = Dog("dog")
    kept: list[Animal] = []
    for pet in [cat, dog, cat]:
        pet.feed()
        kept.append(pet)
    assert cat.fed == 2 and dog.fed == 2 and kept[1] is dog
    last: Animal = cat
    for pet in [Animal("new"), Dog("newer")]:
        last = pet
    last.feed()
    assert last.name == "newer" and last.fed == 2
    for pet in (cat, dog):
        cat = Animal("another")
        pet.feed()
    assert dog.fed == 4 and cat.fed == 0 and kept[0].fed == 3
    for name, pet in [("c", kept[0]), ("d", kept[1])]:
        kept.clear()
        print(name, pet.name)
    for i, (p, q) in [(1, (2, 3)), (4, (5, 6))]:
        print(i + p * q)
    calls: list[Callable[[], int]] = []
    for n in [1, 2, 3]:
        calls.append(partial(times, n, 10))
    assert [c() for c in calls] == [10, 20, 30]
    for xs in [[1, 2], [3]]:
        xs.append(0)
        print(xs)


def test_left_to_a_list() -> None:
    some = [5, 6]
    n = 0
    for t in [*some, 7]:
        n += t
    for t in [
        1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33,
        34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65,
    ]:
        n += t
    assert n == 18 + 2145 and sum([*some, 1]) == 12


def test_unpacking() -> None:
    trace = Trace()
    x, y = [trace.at("a", 1), trace.at("b", 2)]
    assert x == 1 and y == 2 and trace.take() == "a b"
    x, y = [y, x]
    assert x == 2 and y == 1
    p, q = [Animal("p"), Dog("q")]
    assert p.name == "p" and q.name == "q"
    first, *rest = [1, 2, 3]
    assert first == 1 and rest == [2, 3]


def test_folds() -> None:
    trace = Trace()
    a = 3
    b = -4
    assert sum([a, b, 10]) == 9 and sum([0.5, 0.25]) == 0.75 and sum([a]) == 3 and sum([a, b], 5) == 4
    assert max([a, b]) == 3 and min([a, b]) == -4 and max([1.5, float(a)]) == 3.0 and min(["b", "a", "c"]) == "a"
    assert max([trace.at("x", 1), trace.at("y", 2)]) == 2 and trace.take() == "x y"
    assert len([trace.at("x", 1), trace.at("y", 2)]) == 2 and trace.take() == "x y" and len([a]) == 1
    try:
        print(sum([trace.at("x", 1), trace.at("y", -1), trace.at("z", 1)]))
        assert False
    except ValueError:
        assert trace.take() == "x y"
    print(max([0.0, -0.0]), max([-0.0, 0.0]), min([0.0, -0.0]), max([float("nan"), 1.0]), max([1.0, float("nan")]))
    one = Animal("one")
    two = Animal("two")
    assert max([one, two]) is one and min([one, two]) is one and not any([one, two])
    two.feed()
    assert max([one, two]) is two and any([one, two]) and not all([two, one]) and all([two])
    assert max([one, two], key=lambda p: p.name) is two and max([a, b], default=0) == 3
    assert any([False, a > 0]) and not all([a, 0]) and any(["", "x"]) and not any(["", ""])
    assert max([(1, "b"), (1, "c")]) == (1, "c")


async def later(n: int) -> int:
    await asyncio.sleep(0)
    return n


async def awaited() -> list[int]:
    out: list[int] = []
    for t in [await later(1), 2, await later(3)]:
        out.append(t + await later(10))
    for a in [Animal("x"), Dog("y")]:
        a.feed()
        await later(0)
        out.append(a.fed)
    for b in b"\x05\x06":
        out.append(b + await later(0))
    out.append(sum([await later(4), 5]))
    out.append(max([await later(4), await later(5)]))
    return out


def test_in_a_coroutine() -> None:
    assert asyncio.run(awaited()) == [11, 12, 13, 1, 2, 5, 6, 9, 5]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_loops, test_loops.__name__)
    registry.add_test_method(test_loops_over_objects, test_loops_over_objects.__name__)
    registry.add_test_method(test_left_to_a_list, test_left_to_a_list.__name__)
    registry.add_test_method(test_unpacking, test_unpacking.__name__)
    registry.add_test_method(test_in_a_coroutine, test_in_a_coroutine.__name__)
    registry.add_test_method(test_folds, test_folds.__name__)
