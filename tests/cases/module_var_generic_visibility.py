# natpy-test: kind=case expect=run
# summary: module-level variables must be visible to (and usable from) a generic
#   function's inline, header-only body regardless of the variable's source
#   position relative to the function
# exercises: 04-compiler-internals/pipeline.md (emit_header.cpp's function vs.
#   variable emission order), 03-semantics/modules.md §6/§6.1/§6.2/§6.4/§8,
#   01-type-system/generics.md §4 (generic free functions emitted header-only)

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Final


# ---- module-level variable declared BEFORE the generic function using it ----
#
# This direction always worked (the variable's `extern` declaration is
# textually already above the generic function's inline body), but is kept
# here as a baseline alongside the "after" case below.

mvg_before_count: int = 10


def mvg_before_get[T](value: T) -> T:
    assert mvg_before_count == 10
    return value


def test_mvg_before() -> None:
    assert mvg_before_get(5) == 5
    assert mvg_before_get('x') == 'x'


# ---- module-level variable declared AFTER the generic function using it ----
#
# This is the actual repro that motivated hoisting module-variable `extern`
# declarations ahead of every function-emission loop
# (emit_header.cpp) for this generic function's inline body to see it, even
# though the variable appears later in this file's own source order.

def mvg_after_get[T](value: T) -> T:
    assert mvg_after_count == 20
    return value


mvg_after_count: int = 20


def test_mvg_after() -> None:
    assert mvg_after_get(7) == 7
    assert mvg_after_get('y') == 'y'


# ---- generic function that both reads and mutates a module-level variable ----
#
# A bare `int` rebind from inside a function body needs `global` to route
# back to the module-level name, and `global` inside a function body is a
# pre-existing, unrelated gap (see tests/cases/dunder_protocols.py's
# `dunder_del_fires_at_scope_exit` section) -- so, like that fixture, this
# one mutates through an existing mutable container instead of rebinding a
# bare scalar, which needs no `global` statement.

mvg_counter: list[int] = [0]


def mvg_bump[T](value: T) -> T:
    mvg_counter[0] = mvg_counter[0] + 1
    return value


def test_mvg_mutate() -> None:
    mvg_counter[0] = 0
    mvg_bump(1)
    mvg_bump('a')
    mvg_bump(3.0)
    assert mvg_counter[0] == 3


# ---- multiple generic functions in the same module referencing the same
# module-level variable ----

mvg_shared: int = 100


def mvg_read_a[T](value: T) -> int:
    return mvg_shared + 1


def mvg_read_b[T](value: T) -> int:
    return mvg_shared + 2


def mvg_read_c[T](value: T) -> int:
    return mvg_shared + 3


def test_mvg_shared_multi() -> None:
    assert mvg_read_a(0) == 101
    assert mvg_read_b('z') == 102
    assert mvg_read_c(1.5) == 103


# ---- a module-level variable whose own initializer calls an ordinary
# (non-generic) module function -- verifies the header reorder does not
# disturb the real cross-statement initialization-order guarantee
# (modules.md §6.1/§6.2/§6.4): the variable's initializer still runs in
# source order in the .cpp, after `mvg_compute_base`'s own definition.

def mvg_compute_base() -> int:
    return 42


mvg_derived: int = mvg_compute_base() + 1


def mvg_use_derived[T](value: T) -> int:
    return mvg_derived


def test_mvg_derived_init_order() -> None:
    assert mvg_derived == 43
    assert mvg_use_derived(0) == 43


# ---- typing.Final module-level variable referenced from a generic function ----
#
# modules.md §8: a `Final[T]`-annotated module variable gets the same direct-
# init shape with a `const` prefix on its storage -- verify the hoisted
# `extern const ...` declaration still lets a generic function's inline body
# read it correctly.

MVG_FINAL: Final[int] = 7


def mvg_use_final[T](value: T) -> int:
    return MVG_FINAL


def test_mvg_final() -> None:
    assert mvg_use_final(0) == 7
    assert MVG_FINAL == 7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_mvg_before, test_mvg_before.__name__)
    registry.add_test_method(test_mvg_after, test_mvg_after.__name__)
    registry.add_test_method(test_mvg_mutate, test_mvg_mutate.__name__)
    registry.add_test_method(test_mvg_shared_multi, test_mvg_shared_multi.__name__)
    registry.add_test_method(test_mvg_derived_init_order, test_mvg_derived_init_order.__name__)
    registry.add_test_method(test_mvg_final, test_mvg_final.__name__)
