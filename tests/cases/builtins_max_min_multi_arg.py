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


def test_max_min_spread_and_key() -> None:
    xs = [3, 4]
    fs = [1.5, 2.5]
    assert max(1, *xs) == 4 and min(*xs, 2) == 2 and max(0, *fs) == 2.5 and max(*xs, *xs) == 4 and max(*xs) == 4
    assert min(*xs, 2, key=lambda x: -x) == 4 and max("a", "bbb", "cc", key=len) == "bbb"
    assert max(1, 2, key=lambda x: -x) == 1 and min("b", *"ac") == "a"


def test_zip_arities() -> None:
    assert [(a, b, c) for a, b, c in zip([1, 2], "ab", [1.0, 2.0])] == [(1, "a", 1.0), (2, "b", 2.0)]
    assert list(zip([1, 2, 3], "ab", range(5), [True, False])) == [(1, "a", 0, True), (2, "b", 1, False)]
    assert list(zip([1], [2], [3], [4], [5])) == [(1, 2, 3, 4, 5)] and list(zip([7, 8])) == [(7,), (8,)]
    # Each iterator gives its item before the next one is asked, and those after an exhausted one are not.
    it = iter([1, 2, 3, 4, 5, 6, 7])
    assert list(zip(it, it, it)) == [(1, 2, 3), (4, 5, 6)] and next(it, -1) == -1
    pairs = iter([1, 2, 3, 4])
    assert list(zip(pairs, pairs)) == [(1, 2), (3, 4)]
    rest = iter([1, 2, 3, 4, 5])
    assert list(zip(range(2), rest)) == [(0, 1), (1, 2)] and next(rest) == 3
    errors: list[str] = []
    for i in range(5):
        try:
            if i == 0:
                list(zip([1], [2, 3], strict=True))
            elif i == 1:
                list(zip([1, 2], [2], strict=True))
            elif i == 2:
                list(zip([1], [2], [3, 4], strict=True))
            elif i == 3:
                list(zip([1, 2], [2, 3], [3], strict=True))
            else:
                assert list(zip([1, 2], [2, 3], [3, 4], strict=True)) == [(1, 2, 3), (2, 3, 4)]
        except ValueError as e:
            errors.append(str(e))
    assert errors == [
        "zip() argument 2 is longer than argument 1", "zip() argument 2 is shorter than argument 1",
        "zip() argument 3 is longer than arguments 1-2", "zip() argument 3 is shorter than arguments 1-2",
    ]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_max_min_two_args, test_max_min_two_args.__name__)
    registry.add_test_method(test_max_min_three_plus_args, test_max_min_three_plus_args.__name__)
    registry.add_test_method(test_max_min_float_promotion, test_max_min_float_promotion.__name__)
    registry.add_test_method(test_max_min_str, test_max_min_str.__name__)
    registry.add_test_method(test_max_min_user_class, test_max_min_user_class.__name__)
    registry.add_test_method(test_max_min_single_iterable_still_works, test_max_min_single_iterable_still_works.__name__)
    registry.add_test_method(test_max_min_spread_and_key, test_max_min_spread_and_key.__name__)
    registry.add_test_method(test_zip_arities, test_zip_arities.__name__)
