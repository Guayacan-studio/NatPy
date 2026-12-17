# natpy-test: kind=case expect=run
# summary: max()/min() with 2+ separate positional arguments (`max(a, b)`,
#   `min(a, b, c)`), not just the existing single-iterable form
#   (`max(some_list)`). This compiler's function registry has no
#   signature-based overload resolution, so this is handled as its own
#   CPython-argc-dispatch call shape (checker.cpp's type_of_call, mirroring
#   range()'s own precedent) rather than a second `def max(...)` in
#   natpy_stdlib/builtins.py. Covers int/int, mixed int/float promotion,
#   str, a user class with __lt__, and confirms the pre-existing
#   single-iterable form still works unchanged alongside it.
# exercises: 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry


class Box:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value

    def __lt__(self, other: Box) -> bool:
        return self.value < other.value


def test_max_min_two_args() -> None:
    assert max(3, 7) == 7
    assert min(3, 7) == 3
    assert max(7, 3) == 7
    assert min(7, 3) == 3
    assert max(-1, 0) == 0
    assert min(-1, 0) == -1


def test_max_min_three_plus_args() -> None:
    assert max(3, 7, 5) == 7
    assert min(3, 7, 5) == 3
    assert max(1, 2, 3, 4, 5) == 5
    assert min(1, 2, 3, 4, 5) == 1


def test_max_min_float_promotion() -> None:
    x: float = 2.5
    y: int = 4
    assert max(x, y) == 4.0
    assert min(x, y) == 2.5


def test_max_min_str() -> None:
    s1: str = "banana"
    s2: str = "apple"
    assert max(s1, s2) == "banana"
    assert min(s1, s2) == "apple"


def test_max_min_user_class() -> None:
    a: Box = Box(3)
    b: Box = Box(7)
    assert max(a, b).value == 7
    assert min(a, b).value == 3


def test_max_min_single_iterable_still_works() -> None:
    items: list[int] = [1, 9, 2]
    assert max(items) == 9
    assert min(items) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_max_min_two_args, test_max_min_two_args.__name__)
    registry.add_test_method(test_max_min_three_plus_args, test_max_min_three_plus_args.__name__)
    registry.add_test_method(test_max_min_float_promotion, test_max_min_float_promotion.__name__)
    registry.add_test_method(test_max_min_str, test_max_min_str.__name__)
    registry.add_test_method(test_max_min_user_class, test_max_min_user_class.__name__)
    registry.add_test_method(test_max_min_single_iterable_still_works, test_max_min_single_iterable_still_works.__name__)
