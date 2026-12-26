# natpy-test: kind=case expect=run
# summary: an empty `[]` unpacked into a tuple display and an empty `{}` into a dict display, and an empty
#   `[]` as an operand of max() and min()
# exercises: 02-runtime-library/collections.md §10, tuple.md §6

from __future__ import annotations
from test_registry import ITestRegistry


def test_tuple_displays() -> None:
    t = (1, *[])
    assert repr(t) == "(1,)" and len(t) == 1
    names: list[str] = ["b"]
    assert repr((1, *names, 2.5, None)) == "(1, 'b', 2.5, None)"
    assert repr((*[], *names)) == "('b',)"
    assert repr((*[],)) == "()"
    typed: tuple[int, ...] = (1, *[], 2)
    assert typed[1] + 1 == 3
    seen = [repr(y) for y in (1, *[], "a")]
    for y in (1, *[]):
        seen.append(repr(y))
    assert seen == ["1", "'a'", "1"]
    lists: list[list[int]] = [[3]]
    assert repr(([], *lists)) == "([], [3])"


def test_dict_displays() -> None:
    assert {**{}, "a": 1}["a"] + 1 == 2 and repr({"a": 1, **{}}) == "{'a': 1}"
    empty: dict[str, int] = {**{}}
    lists: dict[str, list[int]] = {**{}, "b": [], **{}}
    assert {**{}} == empty and {**{}, **lists} == {"b": []}


def test_max_and_min() -> None:
    assert max([], [1]) == [1] and min([1], []) == []
    assert max([], [1], [0, 5]) == [1] and min([2], [], [1]) == []
    assert repr(max([], [])) == "[]"
    assert max([[]], [[1]]) == [[1]]
    assert max([], ["a"])[0] + "b" == "ab"
    xs: list[int] = []
    assert max(xs, [4])[0] + 1 == 5
    assert max((1, []), (1, [2])) == (1, [2])


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tuple_displays, test_tuple_displays.__name__)
    registry.add_test_method(test_max_and_min, test_max_and_min.__name__)
    registry.add_test_method(test_dict_displays, test_dict_displays.__name__)
