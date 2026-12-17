# natpy-test: kind=case expect=run
# summary: `del xs[a:b:c]` with a step compacts the list in one pass; erasing the selected indices one at a time moved
#   the tail of the list for each, so deleting every other element of a 400 000-element list took minutes
# exercises: 02-runtime-library/collections.md
from __future__ import annotations
from test_registry import ITestRegistry


def test_del_stepped_slices() -> None:
    xs = [i for i in range(10)]
    del xs[::2]
    assert xs == [1, 3, 5, 7, 9]
    ys = [i for i in range(10)]
    del ys[1::3]
    assert ys == [0, 2, 3, 5, 6, 8, 9]
    zs = [i for i in range(10)]
    del zs[::-2]
    assert zs == [0, 2, 4, 6, 8]
    ws = [i for i in range(10)]
    del ws[8:1:-3]
    assert ws == [0, 1, 3, 4, 6, 7, 9]
    vs = ["a", "b", "c", "d"]
    del vs[::2]
    assert vs == ["b", "d"]
    us = [i for i in range(5)]
    del us[::10]
    assert us == [1, 2, 3, 4]
    ts = [i for i in range(5)]
    del ts[3:1:2]
    assert ts == [0, 1, 2, 3, 4]
    empty: list[int] = []
    del empty[::2]
    assert empty == []


def test_del_stepped_slice_of_a_long_list() -> None:
    xs = [i for i in range(400000)]
    del xs[::2]
    assert len(xs) == 200000
    assert xs[0] == 1
    assert xs[-1] == 399999
    del xs[1::2]
    assert len(xs) == 100000
    assert xs[1] == 5
    names = [str(i) for i in range(200000)]
    del names[::-3]
    assert len(names) == 200000 - 66667
    assert names[0] == "0"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_del_stepped_slices, test_del_stepped_slices.__name__)
    registry.add_test_method(test_del_stepped_slice_of_a_long_list, test_del_stepped_slice_of_a_long_list.__name__)
