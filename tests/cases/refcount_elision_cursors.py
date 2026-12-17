# natpy-test: kind=case expect=run
# summary: refcount-elision Phase 3 (cursor inference) -- a local that only
#   borrows a parameter through `->`, never outlives it, never lets it escape
#   is lowered to a bare `T*` alias: no handle, no retain, no release, and
#   still fully transparent (mutation through the alias is visible on the
#   original; reassigning or returning the local opts back out). Loop cursors: a `for`
#   target over a list read in place, a local written from it re-owned once after the loop,
#   and a body that removes elements keeping the owning read.
# exercises: refcount-elision.md, memory-model.md

from __future__ import annotations
from test_registry import ITestRegistry


class Box:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def get(self) -> int:
        return self.n

    def set(self, v: int) -> None:
        self.n = v


# `cfg` is read again after `x = cfg`, so `x` cannot take ownership -> cursor.
def sum3(cfg: Box, extra: Box) -> int:
    x = cfg
    partial = x.get() + x.get()
    return partial + cfg.get() + extra.get()


# Mutation through the alias must land on the same object the caller holds.
def bump_via_alias(b: Box) -> int:
    c = b
    c.set(c.get() + 5)
    return b.get()


# `x` is returned -> escapes -> stays an owning handle, not a cursor.
def passthru(b: Box) -> Box:
    x = b
    return x


# `x` is rebound -> two bindings -> not a cursor.
def rebind(a: Box, b: Box) -> int:
    x = a
    x = b
    return x.get()


def test_cursor_transparent() -> None:
    p = Box(10)
    q = Box(3)
    assert sum3(p, q) == 10 + 10 + 10 + 3
    assert p.n == 10  # untouched


def test_cursor_mutation_visible() -> None:
    b = Box(1)
    assert bump_via_alias(b) == 6
    assert b.n == 6  # the alias wrote through to the caller's object


def test_cursor_opt_outs() -> None:
    b = Box(42)
    assert passthru(b).get() == 42
    assert rebind(Box(1), Box(2)) == 2


def loop_total(bs: list[Box]) -> int:
    s = 0
    for b in bs:
        s += b.n
    return s


def loop_last(bs: list[Box]) -> Box | None:
    last: Box | None = None
    for b in bs:
        last = b
    return last


def loop_best(bs: list[Box]) -> Box | None:
    top: Box | None = None
    top_v = -1
    for b in bs:
        if b.n > top_v:
            top_v = b.n
            top = b
    return top


def loop_first_over(bs: list[Box], limit: int) -> Box | None:
    found: Box | None = None
    for b in bs:
        if b.n > limit:
            found = b
            break
    return found


def loop_grid(grid: list[list[Box]]) -> int:
    s = 0
    for row in grid:
        for b in row:
            s += b.n
    return s


def loop_pop_while_iterating(bs: list[Box]) -> int:
    s = 0
    for b in bs:
        s += b.n
        bs.pop()
    return s


def test_loop_cursors() -> None:
    bs = [Box(3), Box(9), Box(4)]
    assert loop_total(bs) == 16
    assert loop_grid([bs, bs]) == 32
    last = loop_last(bs)
    assert last is not None and last.n == 4
    assert loop_last([]) is None
    best = loop_best(bs)
    assert best is not None and best.n == 9
    over = loop_first_over(bs, 5)
    assert over is not None and over.n == 9
    assert loop_first_over(bs, 100) is None
    # The deferred local outlives the list it was read from.
    kept = loop_last([Box(7), Box(8)])
    assert kept is not None and kept.n == 8
    assert loop_pop_while_iterating([Box(1), Box(2), Box(3)]) == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_loop_cursors, test_loop_cursors.__name__)
    registry.add_test_method(test_cursor_transparent, test_cursor_transparent.__name__)
    registry.add_test_method(test_cursor_mutation_visible, test_cursor_mutation_visible.__name__)
    registry.add_test_method(test_cursor_opt_outs, test_cursor_opt_outs.__name__)
