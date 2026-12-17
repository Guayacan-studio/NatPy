# natpy-test: kind=case expect=run
# summary: a module variable declared `global` and assigned in a function is never moved from at its last use (return, assignment, call argument), under both memory models -- the module-level value survives every read
# exercises: 04-compiler-internals/refcount-elision.md

from __future__ import annotations
from test_registry import ITestRegistry


class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


cache: str = ""
names: list[str] = []
table: dict[str, int] = {}
box: Box = Box(0)
other: str = ""


def compute(n: int) -> str:
    return "value" + str(n)


def take(text: str) -> int:
    return len(text)


def cached(n: int) -> str:
    # Early return of the global, then assignment and a tail return of it.
    global cache
    if cache != "":
        return cache
    cache = compute(n)
    return cache


def into_local() -> str:
    global other
    other = compute(7)
    s: str = other
    return s


def as_argument() -> int:
    global other
    other = compute(9)
    return take(other)


def in_loop(n: int) -> int:
    global cache
    total = 0
    for i in range(n):
        cache = compute(i)
        total += take(cache)
    return total


def list_global() -> int:
    global names
    names = ["a", "b", "c"]
    mine = names
    return len(mine) + len(names)


def dict_global() -> int:
    global table
    table = {"x": 1}
    t = table
    return t["x"] + table["x"]


def object_global() -> int:
    global box
    box = Box(5)
    b = box
    return b.v + box.v


def returned_list() -> list[str]:
    global names
    names = ["p", "q"]
    return names


def test_global_survives_return_and_assignment() -> None:
    assert cached(1) == "value1"
    assert cached(2) == "value1"
    assert cache == "value1"
    assert into_local() == "value7"
    assert other == "value7"


def test_global_survives_call_argument() -> None:
    assert as_argument() == 6
    assert other == "value9"
    assert in_loop(3) == 18
    assert cache == "value2"


def test_global_containers_and_objects_survive() -> None:
    assert list_global() == 6
    assert len(names) == 3
    assert dict_global() == 2
    assert table["x"] == 1
    assert object_global() == 10
    assert box.v == 5
    returned = returned_list()
    assert returned == ["p", "q"]
    assert names == ["p", "q"]
    assert len(returned) + len(names) == 4


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_global_survives_return_and_assignment, test_global_survives_return_and_assignment.__name__)
    registry.add_test_method(test_global_survives_call_argument, test_global_survives_call_argument.__name__)
    registry.add_test_method(test_global_containers_and_objects_survive, test_global_containers_and_objects_survive.__name__)
