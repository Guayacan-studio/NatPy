# natpy-test: kind=case expect=run
# summary: a module whose classes are named `list` and `set` still builds the builtin ones, which are none of its own
# exercises: 01-type-system/runtime-type-info.md
from __future__ import annotations

from test_registry import ITestRegistry


class set:
    n: int

    def __init__(self) -> None:
        self.n = 3


class list:
    pass


def is_own(o: object) -> bool:
    return isinstance(o, list)


def test_builtin_containers() -> None:
    xs = [1]
    xs.append(2)
    assert xs == [1, 2] and [x + 1 for x in xs] == [2, 3] and sorted({2, 1}) == [1, 2]
    assert not isinstance(xs, list) and not isinstance([1], list) and not isinstance({1}, set) and not isinstance((1, 2), list)
    assert is_own(list()) and not is_own(3) and not is_own([1]) and set().n == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_builtin_containers, test_builtin_containers.__name__)
