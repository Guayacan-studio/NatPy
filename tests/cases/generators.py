# natpy-test: kind=case expect=run
# summary: generator functions/expressions, lazy infinite generators, classes implementing __iter__/__next__, and a
#   generator value stored into an Iterator local, field, list element, `object` or tested against a runtime type
# exercises: 03-semantics/control-flow.md, 01-type-system/generics.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Iterator, Iterable


# ---- generators_basic ----

def count_up(n: int) -> Iterator[int]:
    i = 0
    while i < n:
        yield i
        i += 1


def running_totals(values: list[int]) -> Iterator[int]:
    total = 0
    for v in values:
        total += v
        yield total


def collect(n: int) -> list[int]:
    result: list[int] = []
    for x in count_up(n):
        result.append(x)
    return result


def generators_basic__assert_equal_lists(actual: list[int], expected: list[int]) -> None:
    assert len(actual) == len(expected)
    i = 0
    while i < len(actual):
        assert actual[i] == expected[i]
        i += 1


def generators_basic__main() -> None:
    generators_basic__assert_equal_lists(collect(5), [0, 1, 2, 3, 4])
    empty: list[int] = []
    generators_basic__assert_equal_lists(collect(0), empty)
    generators_basic__assert_equal_lists(collect(1), [0])
    totals = running_totals([1, 2, 3, 4])
    collected: list[int] = []
    for t in totals:
        collected.append(t)
    generators_basic__assert_equal_lists(collected, [1, 3, 6, 10])
    total = 0
    for x in count_up(10):
        total += x
    assert total == 45


def test_generators_basic() -> None:
    generators_basic__main()


# ---- generators_iterable_class ----

class generators_iterable_class__Countdown(Iterable[int]):
    start: int

    def __init__(self, start: int) -> None:
        self.start = start

    def __iter__(self) -> Iterator[int]:
        n = self.start
        while n > 0:
            yield n
            n -= 1


def generators_iterable_class__main() -> None:
    cd = generators_iterable_class__Countdown(3)
    try:
        assert isinstance(cd, Iterable[int])
    except TypeError:
        pass
    collected: list[int] = []
    for x in cd.__iter__():
        collected.append(x)
    assert len(collected) == 3
    assert collected[0] == 3
    assert collected[1] == 2
    assert collected[2] == 1
    total = 0
    for x in cd.__iter__():
        total += x
    assert total == 6


def test_generators_iterable_class() -> None:
    generators_iterable_class__main()


# ---- generators_lazy_infinite ----

def count_from(start: int) -> Iterator[int]:
    n = start
    while True:
        yield n
        n += 1


def first_n(start: int, count: int) -> list[int]:
    result: list[int] = []
    for x in count_from(start):
        if len(result) >= count:
            break
        result.append(x)
    return result


def generators_lazy_infinite__assert_equal_lists(actual: list[int], expected: list[int]) -> None:
    assert len(actual) == len(expected)
    i = 0
    while i < len(actual):
        assert actual[i] == expected[i]
        i += 1


def generators_lazy_infinite__main() -> None:
    generators_lazy_infinite__assert_equal_lists(first_n(0, 5), [0, 1, 2, 3, 4])
    generators_lazy_infinite__assert_equal_lists(first_n(10, 3), [10, 11, 12])
    seen: list[int] = []
    for x in count_from(100):
        seen.append(x)
        if x >= 102:
            break
    generators_lazy_infinite__assert_equal_lists(seen, [100, 101, 102])


def test_generators_lazy_infinite() -> None:
    generators_lazy_infinite__main()


# ---- iterator_return_self ----

class iterator_return_self__Countdown(Iterator[int]):
    remaining: int

    def __init__(self, start: int) -> None:
        self.remaining = start

    def __iter__(self) -> Iterator[int]:
        return self

    def __next__(self) -> bool:
        if self.remaining <= 0:
            return False
        self.remaining -= 1
        return True

    def __value__(self) -> int:
        return self.remaining


def iterator_return_self__main() -> None:
    concrete = iterator_return_self__Countdown(3)
    it: Iterable[int] = concrete
    same: Iterator[int] = it.__iter__()
    assert same is concrete
    again: Iterator[int] = same.__iter__()
    assert again is concrete
    collected: list[int] = []
    while again.__next__():
        collected.append(again.__value__())
    assert len(collected) == 3
    assert collected[0] == 2
    assert collected[1] == 1
    assert collected[2] == 0


def test_iterator_return_self() -> None:
    iterator_return_self__main()


# ---- generators_yield_from ----

class yield_from__Animal:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


class yield_from__Dog(yield_from__Animal):
    pass


class yield_from__Bag:
    items: list[int]

    def __init__(self, items: list[int]) -> None:
        self.items = items

    def __iter__(self) -> Iterator[int]:
        yield from self.items

    def twice(self) -> Iterator[int]:
        yield from self.__iter__()
        yield from self


def yield_from__leaf(n: int) -> Iterator[int]:
    i = 0
    while i < n:
        yield i
        i += 1


def yield_from__mid(n: int) -> Iterator[int]:
    yield -1
    yield from yield_from__leaf(n)
    yield from yield_from__leaf(2)


def yield_from__top(n: int) -> Iterator[int]:
    yield 100
    yield from yield_from__mid(n)
    yield 200


def yield_from__sources() -> Iterator[int]:
    yield from [1, 2]
    yield from range(3, 5)
    empty: list[int] = []
    yield from empty
    yield from (ord(c) for c in "ab")
    d: dict[int, str] = {7: "x"}
    yield from d


def yield_from__nested(flag: bool) -> Iterator[int]:
    if flag:
        yield from [10, 11]
    else:
        yield from [20]
    for k in range(2):
        yield from yield_from__leaf(k + 1)
    n = 0
    while n < 2:
        yield from [n * 5]
        n += 1
    try:
        yield from [99]
    except ValueError:
        pass


def yield_from__infinite() -> Iterator[int]:
    n = 0
    while True:
        yield n
        n += 1


def yield_from__delegating_infinite() -> Iterator[int]:
    yield from yield_from__infinite()


def yield_from__boxed(values: list[int]) -> Iterator[object]:
    yield from values


def yield_from__upcast(dogs: list[yield_from__Dog]) -> Iterator[yield_from__Animal]:
    yield from dogs


def yield_from__pairs(a: list[int], b: list[int]) -> Iterator[tuple[int, int]]:
    yield from zip(a, b)


def yield_from__stored() -> Iterator[int]:
    g = yield_from__leaf(3)
    yield from g


def yield_from__collect(it: Iterable[int]) -> list[int]:
    out: list[int] = []
    for x in it:
        out.append(x)
    return out


def yield_from__main() -> None:
    assert yield_from__collect(yield_from__top(3)) == [100, -1, 0, 1, 2, 0, 1, 200]
    assert yield_from__collect(yield_from__sources()) == [1, 2, 3, 4, 97, 98, 7]
    assert yield_from__collect(yield_from__nested(True)) == [10, 11, 0, 0, 1, 0, 5, 99]
    assert yield_from__collect(yield_from__nested(False)) == [20, 0, 0, 1, 0, 5, 99]
    assert yield_from__collect(yield_from__stored()) == [0, 1, 2]
    bag = yield_from__Bag([4, 5])
    assert yield_from__collect(bag.twice()) == [4, 5, 4, 5]

    seen: list[int] = []
    for x in yield_from__delegating_infinite():
        seen.append(x)
        if x >= 2:
            break
    assert seen == [0, 1, 2]

    total = 0
    for o in yield_from__boxed([1, 2, 3]):
        total += 1
    assert total == 3

    names: list[str] = []
    for a in yield_from__upcast([yield_from__Dog("rex"), yield_from__Dog("fido")]):
        names.append(a.name)
    assert names == ["rex", "fido"]

    psum = 0
    for p in yield_from__pairs([1, 2, 3], [10, 20]):
        psum += p[0] * p[1]
    assert psum == 50


class yield_from__Ctx:
    log: list[str]

    def __init__(self, log: list[str]) -> None:
        self.log = log

    def __enter__(self) -> yield_from__Ctx:
        self.log.append("enter")
        return self

    def __exit__(self, exc_type: object | None, exc: object | None, tb: object | None) -> bool:
        self.log.append("exit")
        return False


def yield_from__with(log: list[str]) -> Iterator[int]:
    with yield_from__Ctx(log):
        yield from [1, 2]
        yield 3


def yield_from__generic[T](xs: list[T], ys: list[T]) -> Iterator[T]:
    yield from xs
    yield from ys


def yield_from__more_sources() -> Iterator[int]:
    yield from sorted([3, 1, 2])
    yield from map(lambda v: v * 2, [1, 2])
    yield from filter(lambda v: v > 1, [1, 2, 3])
    yield from (1, 2)
    yield from enumerate_indices(["a", "b"])
    yield from {5}
    yield from reversed([8, 9])
    yield from list(range(2))


def enumerate_indices(xs: list[str]) -> Iterator[int]:
    for i, _s in enumerate(xs):
        yield i


def yield_from__strs() -> Iterator[str]:
    yield from "ab"
    yield from ["c", "d"]


def yield_from__early_return(stop: bool) -> Iterator[int]:
    yield from [1, 2]
    if stop:
        return
    yield from [3, 4]


def yield_from__in_try() -> Iterator[int]:
    try:
        yield from [1, 2]
        yield from yield_from__leaf(2)
    except ValueError:
        pass


class yield_from__Tree:
    value: int
    children: list[yield_from__Tree]

    def __init__(self, value: int, children: list[yield_from__Tree]) -> None:
        self.value = value
        self.children = children

    def walk(self) -> Iterator[int]:
        yield self.value
        for c in self.children:
            yield from c.walk()

    def leaves_first(self) -> Iterator[int]:
        for c in self.children:
            yield from c.leaves_first()
        yield self.value


def yield_from__tree() -> yield_from__Tree:
    return yield_from__Tree(1, [yield_from__Tree(2, [yield_from__Tree(3, [])]), yield_from__Tree(4, [])])


def yield_from__collect_any[T](it: Iterable[T]) -> list[T]:
    out: list[T] = []
    for x in it:
        out.append(x)
    return out


def yield_from__extra_main() -> None:
    log: list[str] = []
    assert yield_from__collect(yield_from__with(log)) == [1, 2, 3]
    assert log == ["enter", "exit"]
    assert yield_from__collect_any(yield_from__generic([1, 2], [3])) == [1, 2, 3]
    assert yield_from__collect_any(yield_from__generic(["a"], ["b"])) == ["a", "b"]
    assert yield_from__collect(yield_from__more_sources()) == [1, 2, 3, 2, 4, 2, 3, 1, 2, 0, 1, 5, 9, 8, 0, 1]
    assert yield_from__collect_any(yield_from__strs()) == ["a", "b", "c", "d"]
    assert yield_from__collect(yield_from__early_return(True)) == [1, 2]
    assert yield_from__collect(yield_from__early_return(False)) == [1, 2, 3, 4]
    assert yield_from__collect(yield_from__in_try()) == [1, 2, 0, 1]
    assert yield_from__collect(yield_from__tree().walk()) == [1, 2, 3, 4]
    assert yield_from__collect(yield_from__tree().leaves_first()) == [3, 2, 4, 1]
    assert yield_from__collect(yield_from__Bag([4, 5]).twice()) == [4, 5, 4, 5]
    lazily = yield_from__Bag([7]).twice()
    assert yield_from__collect(lazily) == [7, 7]
    got: list[int] = []
    for v in yield_from__Bag([1, 2]):
        got.append(v)
    assert got == [1, 2]


def test_generators_yield_from() -> None:
    yield_from__main()
    yield_from__extra_main()


# ---- generator values in Iterator slots ----

class GenHolder:
    it: Iterator[int]
    other: Iterator[int]

    def __init__(self) -> None:
        self.it = count_up(2)
        self.other: Iterator[int] = count_up(1)


def test_generator_values_in_slots() -> None:
    g: Iterator[int] = count_up(3)
    assert list(g) == [0, 1, 2]
    maybe: Iterator[int] | None = count_up(2)
    assert maybe is not None and next(maybe) == 0
    many: list[Iterator[int]] = [count_up(1), count_up(2)]
    assert [len(list(i)) for i in many] == [1, 2]
    h = GenHolder()
    assert list(h.it) == [0, 1] and list(h.other) == [0]
    boxed: object = count_up(1)
    assert boxed is not None
    t: type = int
    assert not isinstance(count_up(1), t)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generators_basic, test_generators_basic.__name__)
    registry.add_test_method(test_generators_iterable_class, test_generators_iterable_class.__name__)
    registry.add_test_method(test_generators_lazy_infinite, test_generators_lazy_infinite.__name__)
    registry.add_test_method(test_iterator_return_self, test_iterator_return_self.__name__)
    registry.add_test_method(test_generators_yield_from, test_generators_yield_from.__name__)
    registry.add_test_method(test_generator_values_in_slots, test_generator_values_in_slots.__name__)
