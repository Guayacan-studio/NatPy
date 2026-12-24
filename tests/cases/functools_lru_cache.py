# natpy-test: kind=case expect=run
# summary: `@lru_cache` / `@lru_cache(maxsize=N)` / `@cache` memoize a function or an instance method per
#   argument tuple (a method's receiver is part of the key), evict the least recently used entry once
#   `maxsize` are held, never cache an exception, and let the body call the cached function recursively.
# exercises: docs/05-stdlib/modules.md (`functools` row), docs/05-stdlib/scope-triage.md (`functools.lru_cache`)

from __future__ import annotations

from functools import cache
from functools import lru_cache

from test_registry import ITestRegistry


lru_calls: list[int] = []


@lru_cache(maxsize=2)
def lru_cache_test__square(x: int) -> int:
    lru_calls.append(x)
    return x * x


@lru_cache
def lru_cache_test__join(a: int, b: str) -> str:
    lru_calls.append(-1)
    return b + str(a)


@lru_cache(maxsize=None)
def lru_cache_test__unbounded(x: int) -> int:
    lru_calls.append(x)
    return x + 1


@lru_cache(maxsize=0)
def lru_cache_test__never_kept(x: int) -> int:
    lru_calls.append(x)
    return x


@lru_cache(maxsize=4)
def lru_cache_test__maybe_negative(x: int) -> int:
    lru_calls.append(x)
    if x < 0:
        raise ValueError("negative")

    return x


@cache
def lru_cache_test__fib(n: int) -> int:
    if n < 2:
        return n

    return lru_cache_test__fib(n - 1) + lru_cache_test__fib(n - 2)


@lru_cache(maxsize=8)
def lru_cache_test__with_default(a: int, b: int = 10) -> int:
    lru_calls.append(a)
    return a + b


class lru_cache_test__Measurer:
    hits: int

    def __init__(self) -> None:
        self.hits = 0

    @lru_cache(maxsize=4)
    def measure(self, text: str, width: int) -> int:
        self.hits += 1
        return len(text) * width


def test_repeated_call_runs_the_body_once() -> None:
    lru_calls.clear()
    assert lru_cache_test__square(3) == 9
    assert lru_cache_test__square(3) == 9
    assert lru_calls == [3]


def test_least_recently_used_entry_is_evicted() -> None:
    lru_calls.clear()
    lru_cache_test__square(11)
    lru_cache_test__square(12)
    lru_cache_test__square(11)
    lru_cache_test__square(13)
    assert lru_calls == [11, 12, 13]
    lru_cache_test__square(11)
    assert lru_calls == [11, 12, 13]
    lru_cache_test__square(12)
    assert lru_calls == [11, 12, 13, 12]


def test_every_argument_is_part_of_the_key() -> None:
    lru_calls.clear()
    assert lru_cache_test__join(1, "a") == "a1"
    assert lru_cache_test__join(1, "a") == "a1"
    assert lru_cache_test__join(2, "a") == "a2"
    assert lru_cache_test__join(1, "b") == "b1"
    assert lru_calls == [-1, -1, -1]


def test_unbounded_and_zero_sized_caches() -> None:
    lru_calls.clear()
    for i in range(20):
        lru_cache_test__unbounded(i)

    for i in range(20):
        lru_cache_test__unbounded(i)

    assert len(lru_calls) == 20
    lru_calls.clear()
    lru_cache_test__never_kept(5)
    lru_cache_test__never_kept(5)
    assert lru_calls == [5, 5]


def test_an_exception_is_not_cached() -> None:
    lru_calls.clear()
    for _ in range(2):
        raised = False
        try:
            lru_cache_test__maybe_negative(-1)
        except ValueError:
            raised = True

        assert raised

    assert lru_calls == [-1, -1]
    assert lru_cache_test__maybe_negative(2) == 2
    assert lru_cache_test__maybe_negative(2) == 2
    assert lru_calls == [-1, -1, 2]


def test_recursion_through_the_cached_name() -> None:
    assert lru_cache_test__fib(60) == 1548008755920


def test_omitted_default_and_explicit_default_are_the_same_call() -> None:
    lru_calls.clear()
    assert lru_cache_test__with_default(1) == 11
    assert lru_cache_test__with_default(1, 10) == 11
    assert lru_cache_test__with_default(1, 20) == 21
    assert len(lru_calls) >= 2


def test_method_cache_is_per_receiver() -> None:
    a = lru_cache_test__Measurer()
    b = lru_cache_test__Measurer()
    assert a.measure("ab", 3) == 6
    assert a.measure("ab", 3) == 6
    assert b.measure("ab", 3) == 6
    assert a.hits == 1
    assert b.hits == 1
    assert a.measure("abc", 3) == 9
    assert a.hits == 2


class LruCacheTestScaled:
    k: int = 2

    @lru_cache
    def scaled(self, x: int) -> int:
        return x * self.k

    def misses(self) -> int:
        return self.scaled.cache_info().misses


def test_lru_cache_info_and_clear() -> None:
    lru_cache_test__fib.cache_clear()
    assert str(lru_cache_test__fib.cache_info()) == "CacheInfo(hits=0, misses=0, maxsize=None, currsize=0)"
    assert lru_cache_test__fib(30) == 832040
    info = lru_cache_test__fib.cache_info()
    assert info.hits == 28 and info.misses == 31 and info.maxsize is None and info.currsize == 31
    lru_cache_test__square.cache_clear()
    for x in [1, 2, 3, 3, 1]:
        lru_cache_test__square(x)
    info = lru_cache_test__square.cache_info()
    assert (info.hits, info.misses, info.currsize) == (1, 4, 2) and info.maxsize == 2
    s = LruCacheTestScaled()
    assert s.scaled(1) == 2 and s.scaled(1) == 2 and s.misses() == 1 and LruCacheTestScaled.scaled.cache_info().hits == 1
    s.scaled.cache_clear()
    assert s.misses() == 0 and s.scaled(1) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_repeated_call_runs_the_body_once, test_repeated_call_runs_the_body_once.__name__)
    registry.add_test_method(
        test_least_recently_used_entry_is_evicted, test_least_recently_used_entry_is_evicted.__name__
    )
    registry.add_test_method(
        test_every_argument_is_part_of_the_key, test_every_argument_is_part_of_the_key.__name__
    )
    registry.add_test_method(
        test_unbounded_and_zero_sized_caches, test_unbounded_and_zero_sized_caches.__name__
    )
    registry.add_test_method(test_an_exception_is_not_cached, test_an_exception_is_not_cached.__name__)
    registry.add_test_method(
        test_recursion_through_the_cached_name, test_recursion_through_the_cached_name.__name__
    )
    registry.add_test_method(
        test_omitted_default_and_explicit_default_are_the_same_call,
        test_omitted_default_and_explicit_default_are_the_same_call.__name__,
    )
    registry.add_test_method(
        test_method_cache_is_per_receiver, test_method_cache_is_per_receiver.__name__
    )
    registry.add_test_method(test_lru_cache_info_and_clear, test_lru_cache_info_and_clear.__name__)
