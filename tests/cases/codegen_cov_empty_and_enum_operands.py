# natpy-test: kind=case expect=run
# summary: containers built of nothing beside typed ones, lists of enum members beside lists of their values, `callable` of what may
#   be None, arrays of different items, a None sought in `[None]`, and other operands of one line each
# exercises: 03-semantics/operators-dunders.md, 05-stdlib/builtins.md
from __future__ import annotations

from array import array
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import IntEnum, StrEnum

from natpy import value_type
from test_registry import ITestRegistry


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Mode(StrEnum):
    ON = "on"


class Plain:
    pass


class Caller:
    def __call__(self) -> int:
        return 1


@value_type
@dataclass
class Hook:
    call: Callable[[int], int]
    names: tuple[str, Callable[[int], int] | None]


@value_type
@dataclass
class Tree:
    n: int
    kids: list[Tree]


def test_containers_of_nothing() -> None:
    print(set(()) == set(), set(()) <= set(), frozenset(()) == frozenset(), set() == set(()), list(()) == list(), dict(()) == {}, set(()) == {1})
    numbers, seen = [1], {1}
    print(numbers + list(()), list(()) + numbers, len(seen | set(())), len(set(()) | seen), len(seen - set(())), len(seen & frozenset(())))
    print({1: 2} | dict(()), dict(()) | {1: 2}, len(seen | frozenset(())), list(()) + list(()) == [])
    pairs: set[tuple[int, int]] = {(1, 2)}
    print(len(pairs | set(())), set([]) == set(), set([1]) == set())


def codes(extra: list[int]) -> int:
    base = [Level.LOW, Level.HIGH]
    return sum(base + extra) + sum(extra + base) + sum([Level.LOW] + extra)


def test_enum_items() -> None:
    modes: list[Mode] = [Mode.ON]
    levels = {Level.LOW}
    print(codes([5]), ",".join(["y"] + modes), ",".join(modes + ["z"]), len(levels | {7}), len({7, 1} & levels))
    numbers = [5]
    numbers += [Level.LOW, Level.HIGH]
    print(sum(numbers), len([Level.LOW] + [Level.HIGH]))


def callables(c: Callable[[], int] | None, v: Caller | None, t: type[Plain] | None, p: Plain | None) -> None:
    print(callable(c), callable(v), callable(t), callable(p), callable(type(p)), callable(Plain), callable(p) or c is None, callable([1]))


def test_callable_of_none() -> None:
    callables(None, None, None, None)
    callables(Caller(), Caller(), Plain, Plain())


def test_arrays() -> None:
    a: array[int] = array("i", [1, 2])
    b: array[float] = array("d", [1.0, 2.0])
    c: array[float] = array("d", [1.0, 2.5])
    print(a == b, a != b, b == a, a == c, a < c, c > a, a <= b, a >= c, a == array("l", [1, 2]))


def nones(a: Plain | None, b: Plain | None, n: int | None, s: str | None) -> None:
    print(a in [None], a in [b], a in (None, b), a not in [None], n in [None], n in [None, 1], s in [None, "a"], s in [None])


def test_none_sought() -> None:
    nones(None, None, None, None)
    nones(Plain(), None, 1, "a")


def test_ordered_percent() -> None:
    od = OrderedDict([("a", 1), ("b", 2)])
    print("%(b)s-%(a)d" % od, "x" % od)


def alike(xs: Sequence[int]) -> str:
    return f"{xs == (1, 2)} {(1, 2) == xs} {xs != (1, 2)} {xs == (1, 2, 3)}"


def alike_or_none(xs: Sequence[int] | None) -> bool:
    return xs == (1, 2)


def test_sequence_and_tuple() -> None:
    print(alike([1, 2]), alike((1, 2)), alike(tuple([1, 2])), alike_or_none((1, 2)), alike_or_none(None), alike_or_none([1]))


def firsts[A, B](pairs: list[tuple[A, B]]) -> list[A]:
    return [a for a, _b in pairs]


def test_lambdas_and_open_parameters() -> None:
    print([(lambda n: (y := n) + y)(x) for x in [1, 2]], (lambda s: (t := s) + t)("a"), len(firsts([])), firsts([(1, "a")]))


def double(x: int) -> int:
    return x * 2


def test_value_types_of_callables() -> None:
    h = Hook(double, ("a", None))
    print(h.call(3), h == Hook(double, ("a", None)), h == Hook(double, ("b", None)))
    t = Tree(1, [Tree(2, [])])
    print(t == Tree(1, [Tree(2, [])]), t == Tree(1, []), t in [Tree(1, []), t])


def test_new_empty_sets() -> None:
    s = {1, 2}
    print(sorted(s | set()), sorted(set((1, 2)) | set()), s & set() == set(), sorted(s - frozenset()), [1] + list())



def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_containers_of_nothing, test_containers_of_nothing.__name__)
    registry.add_test_method(test_enum_items, test_enum_items.__name__)
    registry.add_test_method(test_callable_of_none, test_callable_of_none.__name__)
    registry.add_test_method(test_arrays, test_arrays.__name__)
    registry.add_test_method(test_none_sought, test_none_sought.__name__)
    registry.add_test_method(test_ordered_percent, test_ordered_percent.__name__)
    registry.add_test_method(test_sequence_and_tuple, test_sequence_and_tuple.__name__)
    registry.add_test_method(test_lambdas_and_open_parameters, test_lambdas_and_open_parameters.__name__)
    registry.add_test_method(test_value_types_of_callables, test_value_types_of_callables.__name__)
    registry.add_test_method(test_new_empty_sets, test_new_empty_sets.__name__)
