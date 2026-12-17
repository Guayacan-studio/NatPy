# natpy-test: kind=case expect=run
# summary: `*args: T` vararg parameters -- concrete (`int`/`object`) and
#   generic (own type-parameter) element types, empty/one/several-argument
#   calls, mixed ordinary+vararg parameter lists, indexing/len()/iteration/
#   pass-through-to-Sequence[T], and closure capture of a vararg parameter.
# exercises: docs/03-semantics/functions-and-calls.md §8 (variadic
#   parameters), docs/04-compiler-internals/known-gaps.md gap 1 (framing
#   corrected: `*args: object`/`*args: <concrete T>` already worked; the
#   real, now-fixed gap was call-site codegen for a *generic* function's
#   vararg -- see checker.cpp's type_and_bind_args
#   (vararg_concrete_element_type) and emit_source.cpp's
#   render_vararg_collection) and gap 4 (itertools.chain's
#   vararg-of-generic-T shape, reproduced here directly without itertools).
#
# `*args` collects into a real `list[T]` at each call site (never a tuple --
# a deliberate, documented NatPy divergence, no tuple-boxing overhead), so
# every observable behavior tested here (len/indexing/iteration/emptiness)
# is identical to CPython's own tuple-backed `*args` and this fixture runs
# differentially against the real CPython oracle like any other `kind=case`
# fixture.

from __future__ import annotations
from typing import Iterable, Sequence
from test_registry import ITestRegistry


# ---------------------------------------------------------------------------
# Concrete element type (`int`): zero/one/several arguments.
# ---------------------------------------------------------------------------

def sum_ints(*values: int) -> int:
    total: int = 0
    for v in values:
        total += v
    return total


def test_vararg_concrete_empty_one_several() -> None:
    assert sum_ints() == 0
    assert sum_ints(5) == 5
    assert sum_ints(1, 2, 3, 4) == 10


# ---------------------------------------------------------------------------
# Concrete element type (`object`): heterogeneous-via-erasure, matching
# struct.pack's real need (docs/05-stdlib/modules.md's struct row).
# ---------------------------------------------------------------------------

def describe_all(*values: object) -> str:
    parts: list[str] = []
    for v in values:
        parts.append(str(v))
    return ",".join(parts)


def test_vararg_object_heterogeneous() -> None:
    assert describe_all() == ""
    assert describe_all(1) == "1"
    assert describe_all(1, "x", True) == "1,x,True"


# ---------------------------------------------------------------------------
# Generic function, vararg of its own bare type parameter: `first_of(1, 2,
# 3)` must emit the call site's concrete substitution for `T` into the
# generated C++ collection construction (`make_ref<list<int64_t>>(...)`),
# never the literal, unsubstituted `T`, which would not compile outside the
# generic function's own template body. Concrete `T` is inferred from the
# call site's arguments, never explicitly instantiated.
# ---------------------------------------------------------------------------

def first_of[T](*items: T) -> T:
    return items[0]


def count_items[T](*items: T) -> int:
    n: int = 0
    for _ in items:
        n += 1
    return n


def test_vararg_generic_bare_type_param() -> None:
    assert first_of(1, 2, 3) == 1
    assert first_of("x", "y") == "x"
    assert count_items(1, 2, 3, 4) == 4
    assert count_items() == 0


# ---------------------------------------------------------------------------
# Generic function, vararg of a *container* of its own type parameter
# (`Iterable[T]`) -- the itertools.chain shape known-gaps.md gap 4 calls
# out, reproduced directly (without itertools) with real vararg syntax
# rather than the `list[Iterable[T]]`-plus-literal-argument shape gap 4's
# own doc example used.
# ---------------------------------------------------------------------------

def chain_all[T](*iterables: Iterable[T]) -> list[T]:
    result: list[T] = []
    for it in iterables:
        for x in it:
            result.append(x)
    return result


def count_iterables[T](*iterables: Iterable[T]) -> int:
    return len(iterables)


def test_vararg_generic_container_of_type_param() -> None:
    strs: list[str] = chain_all(["a", "b"], ["c"])
    assert len(strs) == 3
    assert strs[0] == "a"
    assert strs[1] == "b"
    assert strs[2] == "c"

    ints: list[int] = chain_all([1, 2], [3, 4, 5])
    assert len(ints) == 5
    assert ints[4] == 5

    # Zero vararg arguments against a generic vararg-of-container-of-T
    # parameter -- nothing to infer T's concrete substitution from; only
    # the (concrete, T-independent) `int` return type is observed.
    assert count_iterables() == 0


# ---------------------------------------------------------------------------
# Mixing ordinary positional/keyword parameters ahead of the vararg.
# ---------------------------------------------------------------------------

def weighted_sum(a: int, b: str, *rest: float) -> float:
    total: float = float(a) + float(len(b))
    for r in rest:
        total += r
    return total


def test_vararg_mixed_ordinary_and_vararg_params() -> None:
    assert weighted_sum(1, "ab") == 3.0
    assert weighted_sum(1, "ab", 0.5, 0.5) == 4.0
    assert weighted_sum(a=2, b="x") == 3.0


# ---------------------------------------------------------------------------
# Indexing, len(), iteration, and passing the vararg parameter through to
# another `Sequence[T]`-typed parameter (the vararg's own declared C++ type
# is a concrete `list[T]`, which genuinely inherits `Sequence[T]` --
# collections.md §9 -- so this is an ordinary upcast, not special-cased).
# ---------------------------------------------------------------------------

def sum_sequence(values: Sequence[int]) -> int:
    total: int = 0
    i: int = 0
    n: int = len(values)
    while i < n:
        total += values[i]
        i += 1
    return total


def collect_and_forward(*values: int) -> int:
    # len()/indexing directly on the vararg parameter, then forwarded
    # whole to a `Sequence[int]`-typed parameter.
    n: int = len(values)
    assert n == 3
    assert values[0] == 10
    assert values[1] == 20
    assert values[2] == 30
    return sum_sequence(values)


def test_vararg_index_len_iter_and_passthrough() -> None:
    assert collect_and_forward(10, 20, 30) == 60


# ---------------------------------------------------------------------------
# A nested closure/lambda inside the function body capturing the vararg
# parameter (control-flow.md: by-value closure capture).
# ---------------------------------------------------------------------------

def sum_via_closure(*values: int) -> int:
    # A closure capturing the vararg parameter by value (control-flow.md
    # §2): NatPy closures never mutate a captured outer variable via
    # `nonlocal`, so this only reads `values`, never reassigns it.
    def compute() -> int:
        total: int = 0
        for v in values:
            total += v
        return total

    return compute()


def test_vararg_captured_in_nested_closure() -> None:
    assert sum_via_closure(1, 2, 3, 4, 5) == 15
    assert sum_via_closure() == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_vararg_concrete_empty_one_several, test_vararg_concrete_empty_one_several.__name__)
    registry.add_test_method(test_vararg_object_heterogeneous, test_vararg_object_heterogeneous.__name__)
    registry.add_test_method(test_vararg_generic_bare_type_param, test_vararg_generic_bare_type_param.__name__)
    registry.add_test_method(test_vararg_generic_container_of_type_param, test_vararg_generic_container_of_type_param.__name__)
    registry.add_test_method(test_vararg_mixed_ordinary_and_vararg_params, test_vararg_mixed_ordinary_and_vararg_params.__name__)
    registry.add_test_method(test_vararg_index_len_iter_and_passthrough, test_vararg_index_len_iter_and_passthrough.__name__)
    registry.add_test_method(test_vararg_captured_in_nested_closure, test_vararg_captured_in_nested_closure.__name__)
