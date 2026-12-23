# natpy-test: kind=case expect=run
# summary: lists, tuples and IntEnum/StrEnum members order as in CPython, None and NaN included; min/max/sorted/sort
#   need a '<' only from what they compare, the key's results when there is a key
# exercises: 02-runtime-library/collections.md, 05-stdlib/builtins.md

from __future__ import annotations

from enum import IntEnum, StrEnum
from typing import Iterator
from dataclasses import dataclass

from test_registry import ITestRegistry


class P(IntEnum):
    LOW = 1
    HIGH = 2


@dataclass
class Plain:
    x: int


def gen(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def lt(a: tuple[int, int | None], b: tuple[int, int | None]) -> bool:
    return a < b


def test_ordering_and_extremes() -> None:
    xs = [True, False, True]
    print(sum(xs), sorted(xs), sorted(xs, reverse=True), sorted(xs, key=lambda b: not b), max(xs), min(xs))
    xs.sort()
    print(xs)
    xs.sort(key=lambda b: not b)
    print(xs)
    ps = [P.LOW, P.HIGH]
    print(sum(ps), max(ps) == P.HIGH, min(ps), sum(p for p in ps), sum({P.HIGH}), max(P.LOW, P.HIGH) + 1)
    objs = [Plain(3), Plain(1)]
    print(min(objs, key=lambda o: o.x).x, max(objs, key=lambda o: o.x).x)
    print(max([[1, 2], [1, 3]]), min(([1], [0, 5])), max((1, [2]), (1, [1])))
    print(max(gen(4), key=lambda v: -v), min(gen(0), default=7))
    print(max((1, "a"), (1, "b"), (0, "z")))
    nan = float("nan")
    print([1.0] < [nan], [1.0] > [nan], [1.0] <= [nan], (1.0,) > (nan,))
    ts: list[tuple[int, int | None]] = [(2, None), (1, 5)]
    print(sorted(ts))
    ts.append((1, None))
    try:
        print(sorted(ts))
    except TypeError as e:
        print("TypeError")
    try:
        print(lt((1, 2), (1, None)))
    except TypeError as e:
        print("TypeError")
    print(lt((1, None), (1, None)), lt((0, None), (1, 3)))
    a: tuple[int, ...] = (1, 2)
    print(a < (1, 3), a >= (1, 2), max([a, a]))
    m: int | None = max([1, 2])
    print(m)
    e: list[int] = []
    print(sorted(["b", "a"], key=lambda s: [len(s), s]))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_ordering_and_extremes, test_ordering_and_extremes.__name__)
