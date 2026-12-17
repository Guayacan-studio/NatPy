# natpy-test: kind=case expect=run
# summary: refcount-elision Phase 4 (borrowed parameters) -- a `@final` class's
#   statically-dispatched instance method gets the same treatment as a free
#   function: a reference parameter it only reads / dereferences is emitted as
#   a non-owning `T*` and callers pass it with no +1/-1. Transparent: results
#   unchanged, mutation through a borrowed param lands on the caller's object,
#   the param chains straight into other borrowed slots, a param that escapes
#   (stored / returned) stays an owning handle, and a non-`@final` class's
#   equivalent method keeps the owning `Ref<T>`.
# exercises: refcount-elision.md, functions-and-calls.md, memory-model.md

from __future__ import annotations
from typing import final
from test_registry import ITestRegistry


class Cell:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def get(self) -> int:
        return self.v

    def add(self, d: int) -> None:
        self.v = self.v + d


def plain_value(c: Cell) -> int:  # free function, read-only -> borrowed
    return c.get()


@final
class FinalReader:
    factor: int
    kept: Cell

    def __init__(self, factor: int) -> None:
        self.factor = factor
        self.kept = Cell(0)

    # read-only deref -> borrowed `T*`
    def scaled(self, c: Cell) -> int:
        return c.get() * self.factor

    # mutation through the borrowed param -> visible on the caller's object
    def bump(self, c: Cell, d: int) -> None:
        c.add(d)

    # passes the param straight into other borrowed slots (a free function
    # and this class's own borrowed method)
    def relay(self, c: Cell) -> int:
        return plain_value(c) + self.scaled(c)

    # escapes (stored on self) -> stays an owning handle
    def stash(self, c: Cell) -> None:
        self.kept = c

    # escapes (returned) -> stays an owning handle
    def echo(self, c: Cell) -> Cell:
        return c


class PlainReader:  # not `@final` -> its method keeps the owning `Ref<T>`
    factor: int

    def __init__(self, factor: int) -> None:
        self.factor = factor

    def scaled(self, c: Cell) -> int:
        return c.get() * self.factor


def test_final_method_readonly() -> None:
    r = FinalReader(3)
    a = Cell(14)
    assert r.scaled(a) == 42
    assert r.scaled(Cell(5)) == 15        # prvalue caller
    assert a.v == 14                      # untouched


def test_final_method_mutation_visible() -> None:
    r = FinalReader(2)
    a = Cell(10)
    r.bump(a, 5)
    assert a.v == 15                      # the borrowed param wrote through


def test_final_method_relay() -> None:
    r = FinalReader(4)
    a = Cell(6)
    assert r.relay(a) == 6 + 24           # plain_value(a) + r.scaled(a)
    assert a.v == 6                       # untouched


def test_final_method_escape_opt_outs() -> None:
    r = FinalReader(1)
    a = Cell(7)
    assert r.echo(a) is a                 # returned -> the very same object
    r.stash(a)
    assert r.kept is a                    # stored -> the very same object
    a.add(1)
    assert r.kept.v == 8                  # kept aliases the caller's live object


def test_nonfinal_method_still_owns() -> None:
    p = PlainReader(5)
    a = Cell(8)
    assert p.scaled(a) == 40
    assert p.scaled(Cell(3)) == 15        # prvalue caller
    assert a.v == 8


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_final_method_readonly, test_final_method_readonly.__name__)
    registry.add_test_method(test_final_method_mutation_visible, test_final_method_mutation_visible.__name__)
    registry.add_test_method(test_final_method_relay, test_final_method_relay.__name__)
    registry.add_test_method(test_final_method_escape_opt_outs, test_final_method_escape_opt_outs.__name__)
    registry.add_test_method(test_nonfinal_method_still_owns, test_nonfinal_method_still_owns.__name__)
