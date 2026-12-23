# natpy-test: kind=case expect=run
# summary: a module-level variable or function that takes the name of a builtin class (`list`, `str`, `dict`) is
#   that module's own declaration, while a list, string or dict built or annotated in the same module still names
#   the builtin class: in a local, a parameter, a return, a field and a module variable
# exercises: 03-semantics/modules.md, 05-stdlib/builtins.md

from __future__ import annotations

import math

from test_registry import ITestRegistry

list: int = 3
str: int = 4


def dict() -> int:
    return 5


class _Holder:
    items: list[int]

    def __init__(self) -> None:
        self.items = [1]


def _first(xs: list[int], d: dict[str, int]) -> list[int]:
    return [xs[0] + d["k"]]


_G: list[int] = [9]


def test_module_names_shadow_builtins() -> None:
    xs = [1, 2]
    ys = {"a": 1}
    s = "abc" + "d"
    assert len(xs) + list + len(ys) + str + dict() + len(s) == 19
    assert _first([2], {"k": 3}) == [5]
    assert _Holder().items == [1] and _G == [9]


class _Circle:
    pi: float

    def __init__(self) -> None:
        self.pi = 1.0

    def floor(self, x: float) -> int:
        return 7


def _measure(math: _Circle) -> float:
    math.pi += 2.0
    return math.pi + math.floor(1.5)


def test_local_named_like_a_module() -> None:
    c = _Circle()
    assert _measure(c) == 10.0 and c.pi == 3.0
    assert math.pi > 3.1 and math.floor(1.5) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_module_names_shadow_builtins, test_module_names_shadow_builtins.__name__)
    registry.add_test_method(test_local_named_like_a_module, test_local_named_like_a_module.__name__)
