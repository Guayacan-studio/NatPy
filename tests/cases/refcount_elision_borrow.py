# natpy-test: kind=case expect=run
# summary: refcount-elision Phase 4 (borrowed parameters) -- a free-function
#   reference parameter the callee only reads is emitted as a non-owning `T*`
#   and callers pass it with no +1/-1. Transparent: results unchanged,
#   mutation through a borrowed param is visible on the caller's object,
#   borrowed params chain straight through nested calls, lvalue and prvalue
#   callers both work, and a param that escapes stays an owning handle.
# exercises: refcount-elision.md, functions-and-calls.md, memory-model.md

from __future__ import annotations
from test_registry import ITestRegistry


class Cell:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def get(self) -> int:
        return self.v

    def add(self, d: int) -> None:
        self.v = self.v + d


# read-only -> borrowed
def value_of(c: Cell) -> int:
    return c.get()


# borrowed param passed straight through to another borrowed param
def double_value(c: Cell) -> int:
    return value_of(c) + value_of(c)


# mutation through a borrowed param lands on the caller's object
def poke(c: Cell, d: int) -> None:
    c.add(d)


# mutually recursive: each only reads / passes the param onward
def ping(c: Cell, n: int) -> int:
    if n <= 0:
        return c.get()
    return pong(c, n - 1)


def pong(c: Cell, n: int) -> int:
    if n <= 0:
        return c.get() + 1
    return ping(c, n - 1)


# escapes (returned) -> stays an owning handle
def identity(c: Cell) -> Cell:
    return c


# escapes (stored) -> stays an owning handle
def stash(into: list[Cell], c: Cell) -> None:
    into.append(c)


class Ops:
    # a @staticmethod has no receiver -> borrowed like a free function
    @staticmethod
    def sum_of(a: Cell, b: Cell) -> int:
        return a.get() + b.get()

    @staticmethod
    def keep(box: list[Cell], c: Cell) -> None:
        box.append(c)              # c escapes -> owning


def test_borrow_readonly() -> None:
    a = Cell(21)
    assert value_of(a) == 21
    assert double_value(a) == 42
    assert value_of(Cell(9)) == 9        # prvalue caller
    assert a.v == 21                     # untouched


def test_borrow_mutation_visible() -> None:
    a = Cell(1)
    poke(a, 5)
    assert a.v == 6                      # the borrowed param wrote through


def test_borrow_recursion() -> None:
    a = Cell(100)
    assert ping(a, 4) == 100
    assert ping(a, 5) == 101


def test_borrow_escape_opt_outs() -> None:
    a = Cell(7)
    assert identity(a).get() == 7
    box: list[Cell] = []
    stash(box, a)
    assert len(box) == 1 and box[0] is a


def test_borrow_staticmethod() -> None:
    a = Cell(4)
    b = Cell(9)
    assert Ops.sum_of(a, b) == 13
    box: list[Cell] = []
    Ops.keep(box, a)
    assert len(box) == 1 and box[0] is a
    assert a.v == 4 and b.v == 9   # untouched


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_borrow_readonly, test_borrow_readonly.__name__)
    registry.add_test_method(test_borrow_mutation_visible, test_borrow_mutation_visible.__name__)
    registry.add_test_method(test_borrow_recursion, test_borrow_recursion.__name__)
    registry.add_test_method(test_borrow_escape_opt_outs, test_borrow_escape_opt_outs.__name__)
    registry.add_test_method(test_borrow_staticmethod, test_borrow_staticmethod.__name__)
