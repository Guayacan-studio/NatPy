# natpy-test: kind=case expect=run
# summary: a generator call as the argument of a generic function, a class-typed Iterable slot or a '*iterables'
#   parameter, whatever its element type
# exercises: 03-semantics/control-flow.md, 03-semantics/generic-variance.md

from __future__ import annotations

from itertools import product, permutations, combinations, chain, islice, accumulate, takewhile, dropwhile, starmap, groupby
from collections.abc import Iterator, Iterable

from test_registry import ITestRegistry


class A:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class B(A):
    pass


def pairs(n: int) -> Iterator[tuple[int, ...]]:
    for i in range(n):
        yield (i, i + 1, i * i)


def bs(n: int) -> Iterator[B]:
    for i in range(n):
        yield B(i)


def ints(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def objs(it: Iterable[object]) -> int:
    return len(list(it))


def total(it: Iterable[A]) -> int:
    return sum(a.n for a in it)


def lists(n: int) -> Iterator[list[int]]:
    for i in range(n):
        yield [i] * i


def test_generator_arguments() -> None:
    print(list(product([1, 2], [3])))
    print(sorted(permutations([3, 1, 2])))
    print([(i, p) for i, p in enumerate(pairs(3))])
    print(list(enumerate(pairs(2))))
    print(max(pairs(4)), min(combinations([3, 2, 1], 2)))
    print(total(bs(4)), objs(bs(3)), objs(pairs(3)), objs(ints(3)), objs(lists(2)))
    print(list(map(lambda x: x + 1, ints(3))), list(filter(lambda x: x % 2 == 1, ints(5))))
    print(list(map(lambda p: p[0] + len(p), pairs(3))))
    print(list(takewhile(lambda x: x < 3, ints(9))), list(dropwhile(lambda x: x < 3, ints(5))))
    print(list(chain(ints(2), ints(3))), list(islice(ints(9), 3)))
    print(list(chain([1], ints(2))), sum(ints(4)), any(ints(1)), all(ints(3)))
    print(set(ints(3)) == {0, 1, 2}, tuple(ints(3)), sorted(dict(zip(ints(2), lists(2))).items()))
    print(list(zip(ints(3), pairs(3))), sorted(lists(3), reverse=True))
    print([len(list(g)) for k, g in groupby(ints(5), key=lambda v: v // 2)])
    print("".join(map(str, ints(4))), list(reversed(list(ints(3)))))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generator_arguments, test_generator_arguments.__name__)
