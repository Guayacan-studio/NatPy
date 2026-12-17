# natpy-test: kind=case expect=run
# summary: container displays keep CPython's evaluation semantics -- a dict display's repeated key
#   ends up with its LAST value; a tuple display evaluates its elements left to right regardless of
#   toolchain (elements with side effects are hoisted into sequenced temporaries ahead of the
#   `std::tuple` construction rather than relying on braced-init-list order, which MSVC gets wrong
#   for a non-aggregate constructor call -- see tuple_slice_arg, emit_source.cpp); this holds for a
#   plain display, a nested display, a display passed as a call argument, and a display in `return`
#   position. `x in <tuple>` evaluates the needle once and every element of a display before
#   comparing (also left to right under MSVC), and works on any tuple-typed value (not only a
#   display); `x in <list display/call>` builds the haystack exactly once; an empty display takes
#   the element type its sibling elements agree on; `fmt % t` unpacks a `tuple[T, ...]`.
# exercises: 02-runtime-library/collections.md, 02-runtime-library/tuple.md, 02-runtime-library/strings.md
from __future__ import annotations
from test_registry import ITestRegistry

log: list[str] = []


def note(tag: str, value: int) -> int:
    log.append(tag)
    return value


def build(tag: str, values: list[int]) -> list[int]:
    log.append(tag)
    return values


def pair() -> tuple[int, int]:
    return (4, 5)


def test_dict_display_repeated_key_keeps_last_value() -> None:
    d = {"a": 1, "b": 2, "a": 3}
    assert d["a"] == 3
    assert len(d) == 2
    nums = {1: "x", 1: "y", 2: "z", 1: "w"}
    assert nums[1] == "w"
    assert len(nums) == 2


def test_tuple_display_evaluation_order() -> None:
    log.clear()
    t = (note("first", 1), note("second", 2), note("third", 3))
    assert t == (1, 2, 3)
    assert log == ["first", "second", "third"]


def take_tuple(t: tuple[int, int, int]) -> tuple[int, int, int]:
    return t


def test_nested_tuple_display_evaluation_order() -> None:
    log.clear()
    t = (note("first", 1), (note("second", 2), note("third", 3)), note("fourth", 4))
    assert t == (1, (2, 3), 4)
    assert log == ["first", "second", "third", "fourth"]


def test_tuple_display_call_argument_evaluation_order() -> None:
    log.clear()
    result = take_tuple((note("first", 1), note("second", 2), note("third", 3)))
    assert result == (1, 2, 3)
    assert log == ["first", "second", "third"]


def test_tuple_display_return_evaluation_order() -> None:
    def make() -> tuple[int, int, int]:
        return (note("first", 1), note("second", 2), note("third", 3))

    log.clear()
    assert make() == (1, 2, 3)
    assert log == ["first", "second", "third"]


def test_in_tuple_evaluates_once_and_fully() -> None:
    log.clear()
    assert note("needle", 1) in (note("a", 2), note("b", 1), note("c", 3))
    assert log == ["needle", "a", "b", "c"]
    log.clear()
    assert note("needle", 9) not in (note("a", 2), note("b", 1))
    assert log == ["needle", "a", "b"]


def test_in_tuple_value() -> None:
    t = (1, 2)
    assert 1 in t
    assert 3 not in t
    assert 5 in pair()
    assert 6 not in pair()
    words = ("x", "y")
    assert "y" in words
    assert "z" not in words
    empty: tuple[()] = ()
    assert 1 not in empty


def test_in_list_display_builds_haystack_once() -> None:
    log.clear()
    k = 3
    assert k in [1, 2, 3]
    assert k not in [4, 5]
    assert note("needle", 2) in build("hay", [1, 2])
    assert log == ["needle", "hay"]


def test_empty_display_takes_sibling_element_type() -> None:
    grid = [[1, 2], []]
    assert grid == [[1, 2], []]
    assert len(grid[1]) == 0
    grid[1].append(7)
    assert grid[1][0] == 7
    table = {"a": [1], "b": []}
    table["b"].append(2)
    assert table["b"] == [2]


def test_percent_format_var_tuple() -> None:
    xs: list[int] = [7, 8]
    t: tuple[int, ...] = tuple(xs)
    assert "%d+%d" % t == "7+8"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_dict_display_repeated_key_keeps_last_value, test_dict_display_repeated_key_keeps_last_value.__name__
    )
    registry.add_test_method(test_tuple_display_evaluation_order, test_tuple_display_evaluation_order.__name__)
    registry.add_test_method(
        test_nested_tuple_display_evaluation_order, test_nested_tuple_display_evaluation_order.__name__
    )
    registry.add_test_method(
        test_tuple_display_call_argument_evaluation_order, test_tuple_display_call_argument_evaluation_order.__name__
    )
    registry.add_test_method(
        test_tuple_display_return_evaluation_order, test_tuple_display_return_evaluation_order.__name__
    )
    registry.add_test_method(test_in_tuple_evaluates_once_and_fully, test_in_tuple_evaluates_once_and_fully.__name__)
    registry.add_test_method(test_in_tuple_value, test_in_tuple_value.__name__)
    registry.add_test_method(
        test_in_list_display_builds_haystack_once, test_in_list_display_builds_haystack_once.__name__
    )
    registry.add_test_method(
        test_empty_display_takes_sibling_element_type, test_empty_display_takes_sibling_element_type.__name__
    )
    registry.add_test_method(test_percent_format_var_tuple, test_percent_format_var_tuple.__name__)
