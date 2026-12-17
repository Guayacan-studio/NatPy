# natpy-test: kind=case expect=run
"""Formerly known-gaps.md #7: a bare, no-explicit-type-argument generic-class constructor call
(`list()`) couldn't pull its element type from usage context -- neither a subsequent `.append()`
call's argument type on an already-concretely-typed receiver, nor a comprehension's own `elt`
whose overall enclosing type is otherwise fully known. checker.cpp's
type_of_constructor_call_for_tid only ever filled in a bare constructor call's element-type args
from a *bound argument's* own resolved type (`list(some_typed_iterable)`); a zero-argument call
like plain `list()` has no such argument to infer from, so codegen fell back to the
un-instantiated class name and emitted a bare `NatPy::rt::natpy_make_ref<list>()` with no template
argument at all -- a hard compile error.

Fixed by retargeting a still-bare constructor call's own type from its immediate, statically-known
use site (checker.cpp's retarget_bare_constructor_call / retarget_comprehension_elt_bare_
constructor_call, mirroring the existing retarget_container_literal pattern for a `[...]`/`{...}`
literal): a call argument bound to a concrete `list[T]`/`set[T]`/`dict[K, V]` parameter, an
annotated assignment's RHS, a `return` against the declared return type, or a comprehension's own
`elt`. Deliberately narrow -- only this call's own immediate use site, not a fully general
"infer from any later use anywhere in the function" pass; an already-instantiated constructor call
(one with a bound argument of its own) is untouched, and an explicit type argument
(`list[int]()`) always still works as before."""
from __future__ import annotations
from test_registry import ITestRegistry


def build_buckets_append(n: int) -> list[list[int]]:
    result: list[list[int]] = []
    for _ in range(n):
        result.append(list())
    return result


def build_buckets_comprehension(n: int) -> list[list[int]]:
    return [list() for _ in range(n)]


def build_bucket_set(n: int) -> list[set[int]]:
    result: list[set[int]] = []
    for _ in range(n):
        result.append(set())
    return result


def make_default_dict_entry(seed: int) -> dict[int, int]:
    d: dict[int, int] = dict()
    d[seed] = seed
    return d


def test_append_infers_from_receiver_element_type() -> None:
    a = build_buckets_append(3)
    assert len(a) == 3
    for bucket in a:
        assert len(bucket) == 0
    a[0].append(5)
    assert a[0][0] == 5
    assert len(a[1]) == 0


def test_comprehension_elt_infers_from_return_type() -> None:
    b = build_buckets_comprehension(3)
    assert len(b) == 3
    for bucket in b:
        assert len(bucket) == 0
    b[2].append(9)
    assert b[2][0] == 9


def test_bare_set_constructor_infers_from_receiver_element_type() -> None:
    c = build_bucket_set(2)
    assert len(c) == 2
    c[0].add(7)
    assert 7 in c[0]
    assert len(c[1]) == 0


def test_bare_dict_constructor_infers_from_annassign() -> None:
    d = make_default_dict_entry(4)
    assert len(d) == 1
    assert d[4] == 4


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_append_infers_from_receiver_element_type,
                              test_append_infers_from_receiver_element_type.__name__)
    registry.add_test_method(test_comprehension_elt_infers_from_return_type,
                              test_comprehension_elt_infers_from_return_type.__name__)
    registry.add_test_method(test_bare_set_constructor_infers_from_receiver_element_type,
                              test_bare_set_constructor_infers_from_receiver_element_type.__name__)
    registry.add_test_method(test_bare_dict_constructor_infers_from_annassign,
                              test_bare_dict_constructor_infers_from_annassign.__name__)
