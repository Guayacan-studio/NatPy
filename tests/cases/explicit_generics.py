# natpy-test: kind=native-only expect=run
# summary: general call-site explicit generics (`f[T1,...](args)` /
#   `obj.method[T1,...](args)`) for an arbitrary user-defined generic free
#   function or method -- known-gaps.md gap #3, fixed here as a real bug
#   (an extension of the already-working `Box[int](5)`/`list[int]()`
#   constructor-call shape), plus gap #4's exact vararg/list-of-generic-T
#   repro, which now compiles once `T` is supplied explicitly instead of
#   relying on inference
# exercises: 01-type-system/generics.md, sema/checker.cpp's
#   type_of_explicit_generic_call/substitute_function_type_params,
#   emit_source.cpp's emit_call Subscript branch and
#   emit_list_literal_for_param
#
# `native-only`, not a differential `kind=case` fixture: `f[int](x)` on an
# ordinary generic *function* is not valid CPython syntax at runtime at all
# -- a plain `function` object has no `__class_getitem__`/`__getitem__`
# (unlike a *class*, which PEP 695 gives one automatically) -- CPython
# raises `TypeError: 'function' object is not subscriptable` for every
# shape this file exercises. Self-checked via assert/exit code instead,
# cross-checking each explicit call's result against the equivalent
# ordinary *inferred* call wherever one is expressible.

from __future__ import annotations
from typing import Iterable, Iterator, Callable
from itertools import chain, groupby


# ---- simple one-type-param generic free function ----


def first[T](seq: list[T]) -> T:
    return seq[0]


def test_first_explicit_matches_inferred() -> None:
    ints: list[int] = [10, 20, 30]
    assert first[int](ints) == first(ints)
    assert first[int](ints) == 10

    strs: list[str] = ["a", "b", "c"]
    assert first[str](strs) == first(strs)
    assert first[str](strs) == "a"


# ---- two-type-param generic free function (the exact shape
# known-gaps.md gap #3 needs a workaround for -- explicit instantiation
# gives the call's own return type correctly substituted, so even an
# UNANNOTATED local binds correctly here) ----


def pair_up[T, K](a: T, b: K) -> tuple[T, K]:
    return (a, b)


def test_pair_up_explicit_matches_inferred() -> None:
    explicit_result = pair_up[int, str](5, "five")
    inferred_result: tuple[int, str] = pair_up(5, "five")
    assert explicit_result[0] == inferred_result[0]
    assert explicit_result[1] == inferred_result[1]
    assert explicit_result[0] == 5
    assert explicit_result[1] == "five"


# ---- itertools.groupby: the real stdlib two-type-param generic function
# named in known-gaps.md gap #3 (`groupby[T, K](iterable: Iterable[T], key:
# Callable[[T], K]) -> list[tuple[K, list[T]]]`), called both explicitly and
# via inference on the same input, asserting identical results. `identity`
# is a *nested* def (compiles to a real `std::function` value) -- itertools.py's
# own docstring documents that `key` must be nested-function/lambda-shaped,
# not a bare reference to a module-level `def` (a raw C++ function pointer,
# a non-deduced template context) -- unrelated to explicit generics, so
# this test follows the same convention itertools_wave1.py's own groupby
# fixture already establishes.
def test_groupby_explicit_matches_inferred() -> None:
    def identity(s: str) -> str:
        return s

    words: list[str] = ["a", "a", "b", "b", "b", "c"]

    explicit_groups = groupby[str, str](words, identity)
    inferred_groups: list[tuple[str, list[str]]] = groupby(words, identity)

    assert len(explicit_groups) == len(inferred_groups)
    i = 0
    while i < len(explicit_groups):
        e_key, e_group = explicit_groups[i]
        i_key, i_group = inferred_groups[i]
        assert e_key == i_key
        assert len(e_group) == len(i_group)
        j = 0
        while j < len(e_group):
            assert e_group[j] == i_group[j]
            j += 1
        i += 1

    assert explicit_groups[0][0] == "a"
    assert len(explicit_groups[0][1]) == 2
    assert explicit_groups[1][0] == "b"
    assert len(explicit_groups[1][1]) == 3
    assert explicit_groups[2][0] == "c"
    assert len(explicit_groups[2][1]) == 1


# ---- a generic function whose parameter is a `list[Iterable[T]]`, called with a
# literal `[[...], [...]]` argument -- and the real stdlib `itertools.chain`,
# whose own `*iterables: Iterable[T]` vararg takes explicit type arguments the
# same way. ----


def local_chain[T](iterables: list[Iterable[T]]) -> Iterator[T]:
    for it in iterables:
        for x in it:
            yield x


def test_gap4_minimal_repro_explicit() -> None:
    collected: list[str] = []
    for x in local_chain[str]([["a", "b"], ["c"]]):
        collected.append(x)
    assert len(collected) == 3
    assert collected[0] == "a"
    assert collected[1] == "b"
    assert collected[2] == "c"


def test_gap4_real_stdlib_chain_explicit() -> None:
    collected: list[str] = []
    for x in chain[str](["a", "b"], ["c"]):
        collected.append(x)
    assert len(collected) == 3
    assert collected[0] == "a"
    assert collected[1] == "b"
    assert collected[2] == "c"

    # Cross-check against the existing, documented inferred-call workaround
    # (bind through an explicitly, concretely-typed local first) -- both
    # must produce identical results; the inferred path is completely
    # unaffected by explicit generics existing.
    parts: list[Iterable[str]] = [["a", "b"], ["c"]]
    via_inferred: list[str] = []
    for x in chain(*parts):
        via_inferred.append(x)
    assert len(via_inferred) == len(collected)
    k = 0
    while k < len(collected):
        assert via_inferred[k] == collected[k]
        k += 1


# ---- generic instance method, explicit type arguments (`obj.method[T](x)`),
# composed with the receiver's own class-level type parameter ----


class Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def identity[U](self, x: U) -> U:
        return x

    def get(self) -> T:
        return self.value


def test_generic_method_explicit_call() -> None:
    b: Box[int] = Box(5)
    assert b.identity[int](7) == 7
    assert b.identity[str]("hi") == "hi"
    assert b.get() == 5

    s: Box[str] = Box("hello")
    assert s.identity[int](3) == 3
    assert s.get() == "hello"


# ---- nesting: an explicitly-instantiated generic call used as an argument
# to another call, inside a comprehension, and inside a lambda body ----


def add_one(x: int) -> int:
    return x + 1


def test_explicit_call_nesting() -> None:
    xs: list[int] = [10, 20, 30]

    # as an argument to another call
    assert add_one(first[int](xs)) == 11

    # inside a comprehension
    seqs: list[list[int]] = [[1, 2], [3, 4], [5, 6]]
    firsts: list[int] = [first[int](s) for s in seqs]
    assert firsts[0] == 1
    assert firsts[1] == 3
    assert firsts[2] == 5

    # inside a lambda body
    getter: Callable[[list[int]], int] = lambda s: first[int](s)
    assert getter(xs) == 10


# ---- explicit instantiation with a type argument that is itself
# parameterized/generic (`f[list[int]](x)`) ----


def wrap[T](x: T) -> list[T]:
    return [x]


def test_explicit_call_with_parameterized_type_arg() -> None:
    wrapped = wrap[list[int]]([1, 2, 3])
    assert len(wrapped) == 1
    inner = wrapped[0]
    assert len(inner) == 3
    assert inner[0] == 1
    assert inner[1] == 2
    assert inner[2] == 3


def __main__() -> int:
    test_first_explicit_matches_inferred()
    test_pair_up_explicit_matches_inferred()
    test_groupby_explicit_matches_inferred()
    test_gap4_minimal_repro_explicit()
    test_gap4_real_stdlib_chain_explicit()
    test_generic_method_explicit_call()
    test_explicit_call_nesting()
    test_explicit_call_with_parameterized_type_arg()
    return 0
