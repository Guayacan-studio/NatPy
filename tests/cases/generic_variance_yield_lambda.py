# natpy-test: kind=case expect=run
# summary: routes `yield` values and a lambda's implicit-return body through the same
#   maybe_mark_box/maybe_mark_variance_conversion funnel a `def`'s `return` statement already
#   uses (generic-variance.md, Phase 5) -- a generator declared to yield a wider type than its
#   body actually produces, and a lambda flowing into a `Callable[[...], R2]`-typed slot where
#   R2 is a sound covariant widening of the lambda's own body type, both compile and dispatch
#   correctly through the synthesized variance view with no hand-written adapter class.
# exercises: 03-semantics/generic-variance.md, 03-semantics/control-flow.md §3
from __future__ import annotations
from typing import Callable, Iterable, Iterator
from test_registry import ITestRegistry


class gvyl__Animal:
    def speak(self) -> str:
        return "..."


class gvyl__Cat(gvyl__Animal):
    def speak(self) -> str:
        return "meow"


# ---- 1. yield: a generator declared `-> Iterator[Animal]` whose body actually yields Cat
#   instances through a Cat-typed local -- the yielded element itself must convert, independent
#   of whatever Iterator[T]/Generator[T] adapter wraps the coroutine's own return type. ----


def gvyl__cats(n: int) -> Iterator[gvyl__Animal]:
    i = 0
    while i < n:
        cat: gvyl__Cat = gvyl__Cat()
        yield cat
        i += 1


def test_yield_covariant_widening() -> None:
    total = 0
    for animal in gvyl__cats(3):
        assert animal.speak() == "meow"
        total += 1
    assert total == 3


# ---- 2. lambda: a lambda passed to a `Callable[[], Iterable[Animal]]`-typed parameter whose
#   body actually returns a `list[Cat]`-shaped value (through a Cat-typed local list rather than
#   a bare `[...]` literal -- a `return`'s own retargeting helpers, which this lambda routing
#   mirrors exactly, do not retarget a bare container-literal's element type either, only a
#   constructor call/comprehension/ternary; the exact same limitation Return already has). ----


def gvyl__count_via_factory(factory: Callable[[], Iterable[gvyl__Animal]]) -> int:
    total = 0
    for a in factory():
        assert a.speak() == "meow"
        total += 1
    return total


def test_lambda_covariant_return_widening() -> None:
    cats: list[gvyl__Cat] = [gvyl__Cat(), gvyl__Cat()]
    result = gvyl__count_via_factory(lambda: cats)
    assert result == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_yield_covariant_widening, test_yield_covariant_widening.__name__)
    registry.add_test_method(
        test_lambda_covariant_return_widening, test_lambda_covariant_return_widening.__name__
    )
