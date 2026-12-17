# natpy-test: kind=native-only expect=run
# summary: a `range` with step 0 is an EMPTY range and never raises (CPython raises ValueError at construction,
#   so no oracle run) -- `len` 0 whichever way start and stop compare, no members, `IndexError` on an index, an
#   empty `list(...)`, and a `for` / comprehension over it, with a literal or a variable zero step, runs zero
#   iterations (never an infinite loop when start > stop)
# exercises: 03-semantics/control-flow.md, 05-stdlib/builtins.md §3a

from __future__ import annotations


def loop_literal(start: int, stop: int) -> int:
    n = 0
    for i in range(start, stop, 0):
        n += 1
    return n


def loop_variable(start: int, stop: int, step: int) -> int:
    n = 0
    for i in range(start, stop, step):
        n += 1
    return n


def comprehension(start: int, stop: int, step: int) -> int:
    return len([i for i in range(start, stop, step)])


def loop_stored(r: range) -> int:
    n = 0
    for i in r:
        n += 1
    return n


def test_len_and_contains() -> None:
    a = range(0, 5, 0)
    b = range(5, 0, 0)
    c = range(3, 3, 0)
    assert len(a) == 0
    assert len(b) == 0
    assert len(c) == 0
    assert not (5 in a)
    assert not (0 in a)
    assert not (3 in b)
    assert not (3 in c)
    assert 5 not in range(0, 9, 0)


def test_index_and_list() -> None:
    b = range(5, 0, 0)
    try:
        b[0]
        assert False
    except IndexError as e:
        assert str(e) == "range object index out of range"
    try:
        b[-1]
        assert False
    except IndexError as e:
        assert str(e) == "range object index out of range"
    assert list(range(0, 5, 0)) == []
    assert list(b) == []
    assert sum(b) == 0
    assert sorted(range(9, 1, 0)) == []


def test_loops() -> None:
    assert loop_literal(0, 5) == 0
    assert loop_literal(5, 0) == 0
    assert loop_variable(0, 5, 0) == 0
    assert loop_variable(5, 0, 0) == 0
    assert loop_variable(5, 5, 0) == 0
    assert loop_variable(0, 5, 1) == 5
    assert loop_variable(5, 0, -1) == 5
    assert comprehension(5, 0, 0) == 0
    assert comprehension(0, 5, 0) == 0
    assert comprehension(0, 5, 2) == 3
    assert loop_stored(range(5, 0, 0)) == 0
    assert loop_stored(range(0, 5, 0)) == 0
    assert loop_stored(range(0, 5, 2)) == 3


def __main__() -> int:
    test_len_and_contains()
    test_index_and_list()
    test_loops()
    return 0
