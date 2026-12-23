# natpy-test: kind=case expect=run
# summary: comprehensions of None into a nullable slot, functions given to a variadic parameter by a module variable,
#   set().union(*sets), partial with a lambda, pairs with None in a tuple, __exit__ typed with object, outer locals read
#   by every item of a comprehension, struct.unpack as a tuple
# exercises: 02-runtime-library/collections.md, 03-semantics/functions-and-calls.md, 04-compiler-internals/refcount-elision.md
from __future__ import annotations

import struct
from collections.abc import Callable
from functools import partial

from test_registry import ITestRegistry


def nothing_yet(names: list[str]) -> dict[str, str | None]:
    return {n: None for n in names}


def test_comprehension_of_none() -> None:
    p = nothing_yet(["a", "b"])
    p["a"] = "z"
    q: list[int | None] = [None for _ in range(2)]
    q[1] = 4
    assert p["a"] == "z" and p["b"] is None and q == [None, 4]


def up(s: str) -> str:
    return s.upper()


def twice(s: str) -> str:
    return s + s


def run(*fs: Callable[[str], str]) -> str:
    return "".join([f("a") for f in fs])


RUN: str = run(up, twice)


def apply_twice(fn: Callable[[int], int], x: int) -> int:
    return fn(fn(x))


def test_functions_given_away() -> None:
    assert RUN == "Aaa" and partial(apply_twice, lambda a: a + 1)(3) == 5


def test_union_of_sets() -> None:
    ts = [{"a", "b"}, {"c"}]
    assert sorted(set().union(*ts)) == ["a", "b", "c"] and sorted(set().union([2, 1])) == [1, 2]


def test_pairs_with_none() -> None:
    seen: list[str] = []
    for name, tok in (("ann", None), ("dan", "x")):
        seen.append(name + (tok or "-"))
    for name, tok in [("ann", None), ("dan", "x"), ("eve", "y")]:
        seen.append(name + (tok or "-"))
    assert seen == ["ann-", "danx", "ann-", "danx", "evey"]


class Quiet:
    log: list[str]

    def __init__(self) -> None:
        self.log = []

    def __enter__(self) -> Quiet:
        return self

    def __exit__(self, kind: object, value: object, tb: object) -> bool:
        self.log.append("none" if value is None else str(value))
        return True


class Loud:
    def __enter__(self) -> Loud:
        return self

    def __exit__(self, *exc: object) -> None:
        COUNTS.append(len(exc))


COUNTS: list[int] = []


def test_exit_given_objects() -> None:
    q = Quiet()
    with q:
        pass
    with q:
        raise ValueError("x")
    with Loud():
        pass
    assert q.log == ["none", "x"] and COUNTS == [3]


class Bag:
    items: list[int]

    def __init__(self, items: list[int]) -> None:
        self.items = items


def test_outer_locals_in_comprehensions() -> None:
    a = [1, 2]
    assert [(i, a) for i in range(3)][2][1] == [1, 2]
    c = [1, 2]
    assert [Bag(c) for _ in range(3)][2].items == [1, 2]
    key = "k"
    assert [{"key": key, "n": str(i)} for i in range(2)][1]["key"] == "k"
    widths = [1, 2]
    assert [[x * w for x, w in zip(row, widths)] for row in [[1, 1], [2, 2]]] == [[1, 2], [2, 4]]
    marks = ["a", "b"]
    assert [[f"{i}{m}" for i, m in enumerate(marks)] for _ in range(2)] == [["0a", "1b"], ["0a", "1b"]]


def test_struct_unpack() -> None:
    assert repr(struct.unpack("<hH", b"\xfe\xff\xff\xff")) == "(-2, 65535)"
    a, b = struct.unpack("<bB", b"\xff\x02")
    assert a == -1 and b == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_comprehension_of_none, test_comprehension_of_none.__name__)
    registry.add_test_method(test_functions_given_away, test_functions_given_away.__name__)
    registry.add_test_method(test_union_of_sets, test_union_of_sets.__name__)
    registry.add_test_method(test_pairs_with_none, test_pairs_with_none.__name__)
    registry.add_test_method(test_exit_given_objects, test_exit_given_objects.__name__)
    registry.add_test_method(test_outer_locals_in_comprehensions, test_outer_locals_in_comprehensions.__name__)
    registry.add_test_method(test_struct_unpack, test_struct_unpack.__name__)
