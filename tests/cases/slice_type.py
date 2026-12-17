# natpy-test: kind=case expect=run
# summary: `slice` as a first-class builtin value type -- slice(stop)/slice(start, stop[, step]),
#   start/stop/step, ==/hash/repr, indices(), slice-typed subscript keys on list/str (read,
#   assignment, del), slice syntax with `int | None`/None bounds, slice syntax and slice values
#   reaching a user __getitem__, and a slice boxed into an `object` slot
# exercises: collections.md §4, dunder-methods.md §7

from __future__ import annotations
from test_registry import ITestRegistry


class Window:
    cells: list[int]

    def __init__(self) -> None:
        self.cells = [1, 2, 3, 4, 5]

    def __getitem__(self, key: slice) -> list[int]:
        return self.cells[key]


def take(xs: list[int], s: slice) -> list[int]:
    return xs[s]


def describe(o: object) -> str:
    if isinstance(o, slice):
        return "slice to " + str(o.stop)
    return "other"


def test_construction_and_fields() -> None:
    s = slice(1, 3)
    assert s.start == 1 and s.stop == 3 and s.step is None
    one = slice(4)
    assert one.start is None and one.stop == 4 and one.step is None
    three = slice(None, 2, -1)
    assert three.start is None and three.stop == 2 and three.step == -1
    assert repr(s) == "slice(1, 3, None)"
    assert repr(slice(5)) == "slice(None, 5, None)"
    assert repr(slice(1, 5, 2)) == "slice(1, 5, 2)"


def test_equality_and_hash() -> None:
    s = slice(1, 3)
    assert s == slice(1, 3)
    assert s != slice(1, 3, 1)
    assert hash(s) == hash(slice(1, 3))
    seen: dict[slice, str] = {slice(0, 2): "head"}
    assert seen[slice(0, 2)] == "head"


def test_indices() -> None:
    assert slice(None, None, -1).indices(5) == (4, -1, -1)
    assert slice(-10, 10).indices(5) == (0, 5, 1)
    assert slice(1, None, 2).indices(6) == (1, 6, 2)
    raised = False
    try:
        slice(0, 1, 0).indices(3)
    except ValueError:
        raised = True
    assert raised


def test_slice_valued_keys() -> None:
    xs = [1, 2, 3, 4, 5]
    s = slice(1, 3)
    assert xs[s] == [2, 3]
    assert take(xs, slice(None, None, 2)) == [1, 3, 5]
    assert "hello"[slice(1, 3)] == "el"
    ys = [1, 2, 3, 4, 5]
    ys[slice(0, 2)] = [9]
    assert ys == [9, 3, 4, 5]
    del ys[slice(1, 3)]
    assert ys == [9, 5]


def test_optional_bounds_in_slice_syntax() -> None:
    xs = [1, 2, 3, 4, 5]
    start = 1
    stop: int | None = None
    assert xs[start:stop] == [2, 3, 4, 5]
    assert xs[None:2] == [1, 2]
    s = slice(1, 3)
    assert xs[s.start:s.stop] == [2, 3]


def test_user_getitem_receives_slices() -> None:
    w = Window()
    assert w[1:3] == [2, 3]
    assert w[::-2] == [5, 3, 1]
    assert w[slice(3)] == [1, 2, 3]


def test_slice_in_object_slot() -> None:
    assert describe(slice(2, 7)) == "slice to 7"
    assert describe("x") == "other"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_construction_and_fields, test_construction_and_fields.__name__)
    registry.add_test_method(test_equality_and_hash, test_equality_and_hash.__name__)
    registry.add_test_method(test_indices, test_indices.__name__)
    registry.add_test_method(test_slice_valued_keys, test_slice_valued_keys.__name__)
    registry.add_test_method(test_optional_bounds_in_slice_syntax, test_optional_bounds_in_slice_syntax.__name__)
    registry.add_test_method(test_user_getitem_receives_slices, test_user_getitem_receives_slices.__name__)
    registry.add_test_method(test_slice_in_object_slot, test_slice_in_object_slot.__name__)
