# natpy-test: kind=case expect=run
# summary: refcount-elision Phase 3c and 3f, element updates and `while` regions -- a frozen region keeps its hoists through
#   `L[k] op= v` and through `a, L[i] = x, y` of two displays of one length (a swap): the index of an update is evaluated
#   once, every item of a swap before its first store, and an IndexError, ZeroDivisionError or OverflowError leaves the
#   earlier stores; the lists a `while` indexes in its body or its test are hoisted too. A list of `str`, a value type
#   whose `+=` is the program's, a star and a list rebound or grown in the loop are left as they are.
# exercises: refcount-elision.md, control-flow.md
from __future__ import annotations

from array import array
from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


@dataclass(frozen=True)
@value_type
class Sum:
    total: int

    def __add__(self, other: int) -> Sum:
        return Sum(self.total + other)


class Counter:
    calls: int

    def __init__(self) -> None:
        self.calls = 0

    def next(self) -> int:
        self.calls += 1
        return self.calls - 1


class Grid:
    cells: list[int]

    def __init__(self, cells: list[int]) -> None:
        self.cells = cells

    def bump(self, by: int) -> None:
        for i in range(len(self.cells)):
            self.cells[i] += by * i


# ---- updates in place ----

def histogram(xs: list[int], bins: list[int]) -> None:
    for i in range(len(xs)):
        bins[xs[i]] += 1


def scale_all(xs: list[float], by: float) -> None:
    for i in range(len(xs)):
        xs[i] *= by


def every_operator(xs: list[int]) -> None:
    for i in range(len(xs)):
        xs[i] += 7
        xs[i] -= 2
        xs[i] *= 3
        xs[i] //= 2
        xs[i] %= 100
        xs[i] <<= 2
        xs[i] >>= 1
        xs[i] |= 1
        xs[i] &= 63
        xs[i] ^= 5


def from_the_end(xs: list[int]) -> None:
    for i in range(len(xs)):
        xs[-1 - i] += i


def packed(bs: bytearray, xs: array[int]) -> None:
    for i in range(len(bs)):
        bs[i] += 1
        xs[i] -= bs[i]


def update_past_end(xs: list[int], n: int) -> None:
    for i in range(n):
        xs[i] += 10


def update_by_division(xs: list[int], ds: list[int]) -> None:
    for i in range(len(xs)):
        xs[i] //= ds[i]


# ---- swaps ----

def reverse(xs: list[int]) -> None:
    n = len(xs)
    for i in range(n // 2):
        xs[i], xs[n - 1 - i] = xs[n - 1 - i], xs[i]


def bubble(xs: list[float]) -> int:
    swaps = 0
    for i in range(len(xs)):
        for j in range(len(xs) - 1):
            if xs[j] > xs[j + 1]:
                xs[j], xs[j + 1] = xs[j + 1], xs[j]
                swaps += 1
    return swaps


def rotate(xs: list[int], ys: list[int]) -> int:
    last = 0
    for i in range(len(xs)):
        last, xs[i], ys[i] = xs[i], ys[i], last
    return last


def same_slot_twice(xs: list[int]) -> None:
    for i in range(len(xs)):
        xs[i], xs[i] = xs[i] + 1, xs[i] * 10


def swap_past_end(xs: list[int]) -> None:
    for i in range(len(xs)):
        xs[i], xs[i + 1] = xs[i + 1], xs[i]


def store_past_end(xs: list[int]) -> None:
    for i in range(len(xs)):
        xs[i], xs[i + 1] = 7, 8


# ---- while ----

def insertion_sort(xs: list[int]) -> None:
    for i in range(1, len(xs)):
        held = xs[i]
        j = i - 1
        while j >= 0 and xs[j] > held:
            xs[j + 1] = xs[j]
            j -= 1
        xs[j + 1] = held


def find(xs: list[int], x: int) -> int:
    i = 0
    while xs[i] != x:
        i += 1
    return i


def sift_down(heap: list[int], i: int) -> None:
    n = len(heap)
    while 2 * i + 1 < n:
        child = 2 * i + 1
        if child + 1 < n and heap[child + 1] < heap[child]:
            child += 1
        if heap[i] <= heap[child]:
            break
        heap[i], heap[child] = heap[child], heap[i]
        i = child
    else:
        heap[0] += 0


def binary_search(xs: list[int], x: int) -> int:
    lo = 0
    hi = len(xs)
    while lo < hi:
        mid = (lo + hi) // 2
        if xs[mid] < x:
            lo = mid + 1
        else:
            hi = mid
    return lo


def merge(xs: list[int], ys: list[int], out: list[int]) -> None:
    i = 0
    j = 0
    while i < len(xs) and j < len(ys):
        if ys[j] < xs[i]:
            out[i + j] = ys[j]
            j += 1
        else:
            out[i + j] = xs[i]
            i += 1
    while i < len(xs):
        out[i + j] = xs[i]
        i += 1
    while j < len(ys):
        out[i + j] = ys[j]
        j += 1


def while_else(xs: list[int]) -> int:
    i = 0
    while i < len(xs):
        if xs[i] < 0:
            break
        i += 1
    else:
        return xs[0]
    return xs[i]


# ---- left as they are ----

def texts(ss: list[str]) -> None:
    for i in range(len(ss) - 1):
        ss[i], ss[i + 1] = ss[i + 1], ss[i]
        ss[i] += "!"


def sums(ss: list[Sum]) -> None:
    for i in range(len(ss)):
        ss[i] += i


def starred(xs: list[int]) -> int:
    n = 0
    for i in range(len(xs) - 1):
        xs[i], *rest = xs[i + 1], xs[i], 3
        n += len(rest)
    return n


def spread(xs: list[int], pair: tuple[int, int]) -> None:
    for i in range(len(xs) - 1):
        xs[i], xs[i + 1] = (*pair,)


def once(xs: list[int], counter: Counter) -> None:
    for _ in range(len(xs)):
        xs[counter.next()] += 5


def growing(xs: list[int]) -> None:
    i = 0
    while i < len(xs):
        if xs[i] == 1 and len(xs) < 40:
            xs.append(1)
        xs[i] += 1
        i += 1


def rebound(xs: list[int], ys: list[int]) -> int:
    n = 0
    i = 0
    while i < len(xs):
        n += xs[i]
        xs[i] += 1
        xs = ys
        i += 1
    return n


# ---- tests ----

def test_updates() -> None:
    bins = [0] * 4
    histogram([1, 3, 1, 1, 0, -1], bins)
    assert bins == [1, 3, 0, 2]
    fs = [1.5, -2.0, 0.0]
    scale_all(fs, -2.0)
    print(fs)
    xs = [5, -17, 1000, 0]
    every_operator(xs)
    print(xs)
    from_the_end(xs)
    print(xs)
    bs = bytearray([0, 9, 254])
    arr = array("i", [100, 200, 300])
    packed(bs, arr)
    assert list(bs) == [1, 10, 255] and list(arr) == [99, 190, 45]
    grid = Grid([1, 1, 1])
    grid.bump(4)
    assert grid.cells == [1, 5, 9]


def test_updates_that_raise() -> None:
    xs = [1, 2, 3]
    try:
        update_past_end(xs, 5)
        assert False
    except IndexError as e:
        print(e, xs)
    try:
        update_by_division(xs, [2, 0, 1])
        assert False
    except ZeroDivisionError:
        print(xs)
    bs = bytearray([4, 255, 6])
    try:
        packed(bs, array("i", [1, 2, 3]))
        assert False
    except ValueError:
        assert list(bs) == [5, 255, 6]
    small = array("b", [0, -128, 0])
    try:
        packed(bytearray([1, 1, 1]), small)
        assert False
    except OverflowError:
        assert list(small) == [-2, -128, 0]


def test_swaps() -> None:
    xs = [1, 2, 3, 4, 5]
    reverse(xs)
    assert xs == [5, 4, 3, 2, 1]
    reverse([])
    fs = [3.0, 1.0, 2.0, -1.0]
    assert bubble(fs) == 5 and fs == [-1.0, 1.0, 2.0, 3.0]
    a = [1, 2, 3]
    b = [10, 20, 30]
    assert rotate(a, b) == 3
    print(a, b)
    same_slot_twice(a)
    assert a == [100, 200, 300]
    alias = [1, 2, 3]
    assert rotate(alias, alias) == 3
    print(alias)
    for swap in (swap_past_end, store_past_end):
        ys = [1, 2, 3]
        try:
            swap(ys)
            assert False
        except IndexError as e:
            print(e, ys)


def test_while() -> None:
    xs = [5, 2, 9, 1, 5, 6]
    insertion_sort(xs)
    assert xs == [1, 2, 5, 5, 6, 9]
    assert find(xs, 6) == 4
    try:
        find(xs, 7)
        assert False
    except IndexError as e:
        assert str(e) == "list index out of range"
    heap = [9, 1, 2, 3, 4, 5]
    sift_down(heap, 0)
    assert heap == [1, 3, 2, 9, 4, 5]
    sift_down(heap, 0)
    assert heap == [1, 3, 2, 9, 4, 5]
    assert [binary_search(xs, x) for x in (0, 1, 5, 7, 10)] == [0, 0, 2, 5, 6]
    out = [0] * 7
    merge([1, 4, 6, 8], [2, 4, 5], out)
    assert out == [1, 2, 4, 4, 5, 6, 8]
    try:
        merge([1, 4], [2], [0, 0])
        assert False
    except IndexError as e:
        assert str(e) == "list assignment index out of range"
    assert while_else([3, 4]) == 3 and while_else([3, -4, 5]) == -4


def given(xs: list[int] | None) -> int:
    total = 0
    if xs is not None:
        for i in range(len(xs)):
            total += xs[i]
        k = 0
        while k < len(xs):
            total += xs[k]
            k += 1
    return total


def pairs_seen(seen: dict[tuple[int, int], int], n: int) -> None:
    for i in range(n):
        seen[(i, i + 1)] += i


def test_left_as_they_are() -> None:
    assert given([1, 2, 3]) == 12 and given(None) == 0
    seen = {(i, i + 1): 10 for i in range(3)}
    pairs_seen(seen, 3)
    assert [seen[(i, i + 1)] for i in range(3)] == [10, 11, 12]
    ss = ["a", "b", "c"]
    texts(ss)
    assert ss == ["b!", "c!", "a"]
    vs = [Sum(1), Sum(2)]
    sums(vs)
    assert [v.total for v in vs] == [1, 3]
    xs = [1, 2, 3]
    assert starred(xs) == 4 and xs == [2, 3, 3]
    spread(xs, (8, 9))
    assert xs == [8, 8, 9]
    xs = [2, 3, 3]
    counter = Counter()
    once(xs, counter)
    assert xs == [7, 8, 8] and counter.calls == 3
    ones = [1]
    growing(ones)
    assert ones == [2] * 40
    a = [1, 1, 1]
    b = [5, 6, 7]
    assert rebound(a, b) == 14 and a == [2, 1, 1] and b == [5, 7, 8]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_updates, test_updates.__name__)
    registry.add_test_method(test_updates_that_raise, test_updates_that_raise.__name__)
    registry.add_test_method(test_swaps, test_swaps.__name__)
    registry.add_test_method(test_while, test_while.__name__)
    registry.add_test_method(test_left_as_they_are, test_left_as_they_are.__name__)
