# natpy-test: kind=case expect=run
# summary: tuple iteration (homogeneous/heterogeneous shapes), unpacking in for-loops and comprehensions, and variadic (*args) parameters
# exercises: tuple.md, 03-semantics/control-flow.md, 02-runtime-library/tuple.md, functions-and-calls.md §8

from __future__ import annotations
from test_registry import ITestRegistry
from typing import cast


# ---- tuple_iteration_heterogeneous ----

record: tuple[int, str, float] = (1, 'hello', 9.5)


def test_tuple_iteration_heterogeneous() -> None:
    seen_int: bool = False
    seen_str: bool = False
    seen_float: bool = False
    count: int = 0
    for x in record:
        count = count + 1
        try:
            i: int = cast(int, x)
            assert i == 1
            seen_int = True
        except ValueError:
            try:
                s: str = cast(str, x)
                assert s == 'hello'
                seen_str = True
            except ValueError:
                f: float = cast(float, x)
                assert f == 9.5
                seen_float = True
    assert count == 3
    assert seen_int
    assert seen_str
    assert seen_float


# ---- tuple_iteration_homogeneous ----

nums: tuple[int, int, int] = (1, 2, 3)


def test_tuple_iteration_homogeneous() -> None:
    total: int = 0
    count: int = 0
    for x in nums:
        total = total + cast(int, x)
        count = count + 1
    assert count == 3
    assert total == 6


# ---- for_tuple_unpacking ----

d: dict[str, int] = dict()


def test_for_tuple_unpacking() -> None:
    d['a'] = 1
    d['bb'] = 2
    d['ccc'] = 3
    total: int = 0
    key_chars: int = 0
    seen: dict[str, int] = dict()
    for k, v in d.items():
        total = total + v
        key_chars = key_chars + len(k)
        seen[k] = v * 10
    assert total == 6
    assert key_chars == 6
    assert len(seen) == 3
    assert seen['a'] == 10
    assert seen['bb'] == 20
    assert seen['ccc'] == 30
    product: int = 1
    for k2, v2 in d.items():
        product = product * v2
        assert len(k2) == v2
    assert product == 6
    pair_total: int = 0
    for ok, ov in d.items():
        inner: int = 0
        for ik, iv in d.items():
            inner = inner + iv
            assert len(ik) == iv
        assert inner == 6
        pair_total = pair_total + ov * inner
        assert len(ok) == ov
    assert pair_total == 36
    pairs: list[tuple[str, int]] = [('x', 10), ('y', 20), ('z', 30)]
    joined: str = ''
    weighted: int = 0
    step: int = 1
    for name, weight in pairs:
        joined = joined + name
        weighted = weighted + weight * step
        step = step + 1
    assert joined == 'xyz'
    assert weighted == 10 + 40 + 90


# ---- comprehension_tuple_unpacking ----

def test_comprehension_tuple_unpacking() -> None:
    pairs: list[tuple[str, int]] = [('x', 10), ('y', 20), ('z', 30)]
    names: list[str] = [name for name, weight in pairs]
    assert names == ['x', 'y', 'z']
    weights: list[int] = [weight for name, weight in pairs if weight > 10]
    assert weights == [20, 30]
    kv_dict: dict[str, int] = dict()
    kv_dict['a'] = 1
    kv_dict['bb'] = 2
    kv_dict['ccc'] = 3
    key_lengths: list[int] = [len(k) * v for k, v in kv_dict.items()]
    assert sum(key_lengths) == 1 + 4 + 9
    doubled: dict[str, int] = {k: v * 2 for k, v in kv_dict.items()}
    assert doubled['a'] == 2
    assert doubled['bb'] == 4
    assert doubled['ccc'] == 6
    chars: list[str] = [c for c in 'ab']
    assert chars == ['a', 'b']


# ---- tuple_local_reused_across_calls ----

# Regression for a real miscompile: a bare (unannotated) local bound from a
# tuple literal (`size = (w, h)`) used to type as an argument-less `tuple`
# (checker.cpp's Tuple-literal handling never back-filled `id.args`), which
# rendered as `std::tuple<>` at the local's own C++ declaration -- wrong even
# on the *first* use, not just a later reuse. Covers a free function and a
# classmethod, and both a single use and multiple reuses (2, then 3) of the
# same tuple local inside one list literal, since the original report wasn't
# sure whether 2 vs 3 reuses mattered (they don't -- even a single use was
# already broken).


def combine_pair(a: tuple[int, int], b: tuple[int, int]) -> int:
    return a[0] + a[1] + b[0] + b[1]


class PointPairFactory:
    @classmethod
    def combine(cls, a: tuple[int, int], b: tuple[int, int]) -> int:
        return a[0] + a[1] + b[0] + b[1]


def test_tuple_local_single_use() -> None:
    size: tuple[int, int] = (10, 20)
    assert combine_pair((0, 0), size) == 30


def test_tuple_local_reused_in_list_literal() -> None:
    w: int = 10
    h: int = 20
    size: tuple[int, int] = (w, h)
    results: list[int] = [
        combine_pair((0, 0), size),
        combine_pair((w, 0), size),
        combine_pair((0, h), size),
    ]
    assert results == [30, 40, 50]


def test_tuple_local_reused_via_classmethod() -> None:
    w: int = 10
    h: int = 20
    size: tuple[int, int] = (w, h)
    results: list[int] = [
        PointPairFactory.combine((0, 0), size),
        PointPairFactory.combine((w, 0), size),
        PointPairFactory.combine((0, h), size),
    ]
    assert results == [30, 40, 50]


# ---- variadic_args ----

def total(prefix: int, *nums: int) -> int:
    acc: int = prefix
    for n in nums:
        acc = acc + n
    return acc


def trait_count(**traits: str) -> int:
    return len(traits)


def describe(name: str, **traits: str) -> str:
    return name + ':' + traits['color'] + ':' + traits['size']


def scaled(x: int, *, factor: int=2) -> int:
    return x * factor


def test_variadic_args() -> None:
    assert total(10) == 10
    assert total(10, 1, 2, 3) == 16
    assert trait_count() == 0
    assert trait_count(color='red', size='large') == 2
    d2: str = describe('widget', color='red', size='large')
    assert d2 == 'widget:red:large'
    assert scaled(5) == 10
    assert scaled(5, factor=3) == 15


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tuple_iteration_heterogeneous, test_tuple_iteration_heterogeneous.__name__)
    registry.add_test_method(test_tuple_iteration_homogeneous, test_tuple_iteration_homogeneous.__name__)
    registry.add_test_method(test_for_tuple_unpacking, test_for_tuple_unpacking.__name__)
    registry.add_test_method(test_comprehension_tuple_unpacking, test_comprehension_tuple_unpacking.__name__)
    registry.add_test_method(test_tuple_local_single_use, test_tuple_local_single_use.__name__)
    registry.add_test_method(test_tuple_local_reused_in_list_literal, test_tuple_local_reused_in_list_literal.__name__)
    registry.add_test_method(test_tuple_local_reused_via_classmethod, test_tuple_local_reused_via_classmethod.__name__)
    registry.add_test_method(test_variadic_args, test_variadic_args.__name__)
