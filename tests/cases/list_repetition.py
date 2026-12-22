# natpy-test: kind=case expect=run
# summary: `list[T] * int`, `int * list[T]` and `*=`: a new list (or the same one, in place) whose reference elements are
#   shared, as CPython's `[obj] * 3`; comprehensions over a range or a sized container
# exercises: 02-runtime-library/collections.md, 03-semantics/control-flow.md
from __future__ import annotations
from test_registry import ITestRegistry


class Counter:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


def test_list_mult_scalar() -> None:
    xs: list[int] = [0] * 5
    assert len(xs) == 5
    i: int = 0
    while i < 5:
        assert xs[i] == 0
        i = i + 1


def test_int_mult_list() -> None:
    xs: list[int] = 3 * [7, 8]
    assert len(xs) == 6
    assert xs[0] == 7
    assert xs[1] == 8
    assert xs[2] == 7
    assert xs[3] == 8
    assert xs[4] == 7
    assert xs[5] == 8


def test_list_mult_zero_and_negative() -> None:
    xs: list[int] = [1, 2, 3] * 0
    assert len(xs) == 0
    ys: list[int] = [1, 2, 3] * -2
    assert len(ys) == 0


def test_list_mult_aliases_reference_elements() -> None:
    c: Counter = Counter(0)
    xs: list[Counter] = [c] * 3
    assert len(xs) == 3
    xs[0].value = 42
    assert xs[1].value == 42
    assert xs[2].value == 42
    assert xs[0] is xs[1]


def test_repetition_shapes() -> None:
    for n in range(-1, 5):
        k = max(n, 0)
        a = [1, 2, 3] * n
        assert len(a) == 3 * k
        for i in range(len(a)):
            assert a[i] == i % 3 + 1
        b = n * [1.5]
        assert len(b) == k and all(x == 1.5 for x in b)
        c = [True, False] * n
        assert len(c) == 2 * k and all(c[i] == (i % 2 == 0) for i in range(len(c)))
        d: list[str | None] = [None, "x"] * n
        assert d.count("x") == k and d.count(None) == k
        e = [(1, "p")] * n
        assert len(e) == k and all(t == (1, "p") for t in e)
    empty: list[int] = []
    assert len(empty * 5) == 0 and len(empty * (1 << 62)) == 0


def test_repetition_is_a_new_list() -> None:
    xs = [1, 2]
    once = xs * 1
    assert once is not xs
    once.append(3)
    assert len(xs) == 2
    rows = [[0] * 2] * 2
    assert rows[0] is rows[1]


def test_repetition_in_place() -> None:
    xs = [1, 2]
    alias = xs
    xs *= 3
    assert alias is xs and len(alias) == 6 and alias[5] == 2 and alias[4] == 1
    xs *= 1
    assert alias is xs and len(alias) == 6
    xs *= 0
    assert alias is xs and len(alias) == 0
    xs *= 4
    assert len(alias) == 0
    c = Counter(7)
    cs = [c, Counter(8)]
    held = cs
    cs *= 2
    assert held[2] is c and held[3] is held[1] and len(held) == 4
    cs *= -1
    assert len(held) == 0 and c.value == 7


def note(log: list[str], what: str, value: int) -> int:
    log.append(what)
    return value


def test_repetition_evaluates_items_before_the_count() -> None:
    log: list[str] = []
    xs = [note(log, "a", 1), note(log, "b", 2)] * note(log, "n", 2)
    ys = note(log, "m", 2) * [note(log, "c", 3)]
    assert "".join(log) == "abnmc"
    assert len(xs) == 4 and xs[3] == 2 and len(ys) == 2


def test_repetition_keeps_its_items_alive() -> None:
    kept: list[Counter] = [Counter(5)] * 100
    more = kept * 3
    del kept[1:]
    del more[:299]
    assert kept[0] is more[0] and more[0].value == 5
    texts = ["a long enough text " + str(len(more))] * 50
    texts = texts[:1]
    assert texts[0] == "a long enough text 1"


def test_repetition_too_long() -> None:
    raised = 0
    xs = [1, 2]
    try:
        xs = xs * (1 << 62)
    except MemoryError:
        raised += 1
    try:
        xs *= 1 << 62
    except MemoryError:
        raised += 1
    try:
        xs = [3] * ((1 << 63) - 1)
    except MemoryError:
        raised += 1
    assert raised == 3 and len(xs) == 2


def stops(i: int) -> int:
    if i == 3:
        raise ValueError("stop")
    return i


def test_comprehension_over_a_sized_source() -> None:
    assert len([i for i in range(5, 5)]) == 0 and len([i for i in range(5, -5)]) == 0
    squares = [i * i for i in range(-3, 2000)]
    assert len(squares) == 2003 and squares[0] == 9 and squares[-1] == 1999 * 1999
    down = [i for i in range(10, 0, -3)]
    assert len(down) == 4 and down[3] == 1
    raised = False
    try:
        [stops(i) for i in range(1 << 62)]
    except ValueError:
        raised = True
    assert raised
    names = [str(x) for x in squares]
    assert len(names) == 2003 and names[1] == "4"
    pairs = [(i, c) for i in range(3) for c in "ab"]
    assert len(pairs) == 6 and pairs[5] == (2, "b")
    letters = [c for c in "a\u00f1\u4e2d"]
    assert len(letters) == 3 and letters[1] == "\u00f1"
    nested = [[j for j in range(i)] for i in range(4)]
    assert [len(row) for row in nested][3] == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_list_mult_scalar, test_list_mult_scalar.__name__)
    registry.add_test_method(test_int_mult_list, test_int_mult_list.__name__)
    registry.add_test_method(test_list_mult_zero_and_negative, test_list_mult_zero_and_negative.__name__)
    registry.add_test_method(test_list_mult_aliases_reference_elements,
                              test_list_mult_aliases_reference_elements.__name__)
    registry.add_test_method(test_repetition_shapes, test_repetition_shapes.__name__)
    registry.add_test_method(test_repetition_is_a_new_list, test_repetition_is_a_new_list.__name__)
    registry.add_test_method(test_repetition_in_place, test_repetition_in_place.__name__)
    registry.add_test_method(test_repetition_evaluates_items_before_the_count, test_repetition_evaluates_items_before_the_count.__name__)
    registry.add_test_method(test_repetition_keeps_its_items_alive, test_repetition_keeps_its_items_alive.__name__)
    registry.add_test_method(test_repetition_too_long, test_repetition_too_long.__name__)
    registry.add_test_method(test_comprehension_over_a_sized_source, test_comprehension_over_a_sized_source.__name__)
