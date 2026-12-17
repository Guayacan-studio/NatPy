# natpy-test: kind=case expect=run
# summary: a loop or comprehension over an element/slice/field of a call result (`f()[0]`, `f()[0][1:3]`, `g().items`) keeps the iterated object alive for the whole loop, for every iterable kind, under both memory models
# exercises: 03-semantics/control-flow.md §1, 02-runtime-library/tuple.md §4

from __future__ import annotations
from test_registry import ITestRegistry


class Box:
    items: list[str]
    tags: set[int]

    def __init__(self) -> None:
        self.items = ["alpha-" + "x" * 30, "beta-" + "y" * 30]
        self.tags = {1, 2, 3}


def tl() -> tuple[list[str], int]:
    return (["a" * 40 + str(i) for i in range(4)], 1)


def ts() -> tuple[set[int], int]:
    return ({1, 2, 3, 4}, 1)


def td() -> tuple[dict[str, int], int]:
    return ({"k" + "z" * 30: 1, "m" + "z" * 30: 2}, 1)


def tstr() -> tuple[str, int]:
    return ("hello world " * 5, 1)


def tbytes() -> tuple[bytes, int]:
    return (b"hello world " * 5, 1)


def ttup() -> tuple[tuple[str, str], int]:
    return (("p" * 40, "q" * 40), 1)


def tbox() -> tuple[Box, int]:
    return (Box(), 1)


def nested() -> tuple[tuple[list[str], int], int]:
    return ((["n" * 40, "m" * 40], 1), 2)


def lst() -> list[tuple[list[str], int]]:
    return [(["l" * 40, "k" * 40], 1)]


def churn() -> int:
    # Allocations that would reuse the memory of an object freed too early.
    total = 0
    for i in range(8):
        total += len(["z" * 40 + str(i) for _ in range(4)])
    return total


def test_for_over_temporary_tuple_element() -> None:
    n = 0
    for s in tl()[0]:
        churn()
        n += len(s)
    assert n == 4 * 41
    n = 0
    for s in tl()[0][1:3]:
        churn()
        n += len(s)
    assert n == 2 * 41
    n = 0
    for v in ts()[0]:
        churn()
        n += v
    assert n == 10
    n = 0
    for k in td()[0]:
        churn()
        n += len(k)
    assert n == 2 * 31
    n = 0
    for k, v in td()[0].items():
        churn()
        n += len(k) + v
    assert n == 2 * 31 + 3
    n = 0
    for c in tstr()[0]:
        churn()
        n += len(c)
    assert n == 60
    n = 0
    for c in tstr()[0][2:9]:
        churn()
        n += len(c)
    assert n == 7
    n = 0
    for b in tbytes()[0]:
        churn()
        n += b
    assert n == sum(b"hello world " * 5)
    n = 0
    for p in ttup()[0]:
        churn()
        n += len(p)
    assert n == 80


def test_for_over_temporary_field_and_nested() -> None:
    n = 0
    for s in tbox()[0].items:
        churn()
        n += len(s)
    assert n == 71
    n = 0
    for t in tbox()[0].tags:
        churn()
        n += t
    assert n == 6
    n = 0
    for s in nested()[0][0]:
        churn()
        n += len(s)
    assert n == 80
    n = 0
    for s in lst()[0][0]:
        churn()
        n += len(s)
    assert n == 80


def test_comprehensions_over_temporary_tuple_element() -> None:
    assert len([s for s in tl()[0]]) == 4
    assert sum([len(s) for s in tl()[0][1:]]) == 3 * 41
    assert len({v for v in ts()[0]}) == 4
    assert len({k: 1 for k in td()[0]}) == 2
    assert len([c for c in tstr()[0]]) == 60
    assert sum(len(s) for s in tl()[0]) == 4 * 41
    assert len([b for b in tbytes()[0]]) == 60


def test_iteration_helpers_over_temporary_tuple_element() -> None:
    n = 0
    for i, s in enumerate(tl()[0]):
        churn()
        n += i + len(s)
    assert n == 6 + 4 * 41
    n = 0
    for s in reversed(tl()[0]):
        churn()
        n += len(s)
    assert n == 4 * 41
    n = 0
    for s in sorted(tl()[0]):
        churn()
        n += len(s)
    assert n == 4 * 41


def test_loop_pins_iterated_object_against_rebinding() -> None:
    box = Box()
    seen = 0
    for t in box.tags:
        box.tags = {99}
        churn()
        seen += 1
    assert seen == 3
    names = "abc"
    out = ""
    for ch in names:
        names = "zzz"
        out += ch
    assert out == "abc"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_for_over_temporary_tuple_element, test_for_over_temporary_tuple_element.__name__)
    registry.add_test_method(test_for_over_temporary_field_and_nested, test_for_over_temporary_field_and_nested.__name__)
    registry.add_test_method(test_comprehensions_over_temporary_tuple_element, test_comprehensions_over_temporary_tuple_element.__name__)
    registry.add_test_method(test_iteration_helpers_over_temporary_tuple_element, test_iteration_helpers_over_temporary_tuple_element.__name__)
    registry.add_test_method(test_loop_pins_iterated_object_against_rebinding, test_loop_pins_iterated_object_against_rebinding.__name__)
