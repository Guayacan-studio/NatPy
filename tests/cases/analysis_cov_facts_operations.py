# natpy-test: kind=case expect=run
# summary: operations whose proofs depend on the exact operand: a str beside a StrEnum member, a `yield` that only an
#   unreachable branch holds, a decorated function's name returned from inside its wrapper, `print` and `next` as names of
#   the program's own functions, and calls of a function that raises only on one path
# exercises: 04-compiler-internals/noexcept-inference.md §5-6, 04-compiler-internals/ownership-ir.md §3
from __future__ import annotations

import functools
from collections.abc import Callable, Iterator
from enum import StrEnum

from test_registry import ITestRegistry


class Mode(StrEnum):
    SLOW = "slow"
    FAST = "fast"


def after(prefix: str, mode: Mode) -> str:
    return prefix + mode if prefix < mode else mode + prefix


def test_text_beside_an_enum() -> None:
    assert after("a-", Mode.FAST) == "a-fast"
    assert after("z-", Mode.SLOW) == "slowz-"
    assert Mode.FAST in "breakfast" and Mode.SLOW not in "breakfast"


# The `yield` never runs and is all that makes this a generator.
def nothing(n: int) -> Iterator[int]:
    return
    if n > 0:
        yield n


def nothing_in_a_loop(n: int) -> Iterator[int]:
    if n < 100:
        return
        while n:
            yield n
            n -= 1


def test_unreachable_yield() -> None:
    assert list(nothing(3)) == [] and next(nothing(1), 7) == 7
    assert sum(nothing_in_a_loop(3)) == 0


calls: list[str] = []


def logged[**P, R](fn: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        def label() -> str:
            return fn.__name__

        calls.append(label())
        return fn(*args, **kwargs)

    return wrapper


@logged
def double(n: int) -> int:
    return n * 2


def test_name_in_a_wrapper() -> None:
    assert double(4) == 8 and calls == ["double"]


class Item:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag


def through(print: Callable[[Item], str], next: Callable[[Item], str], item: Item) -> str:
    return print(item) + next(item) + print(Item("new"))


def test_names_over_builtins() -> None:
    assert through(lambda i: i.tag, lambda i: i.tag + "!", Item("a")) == "aa!new"


def positive(n: int) -> int:
    if n < 0:
        raise ValueError("negative")
    return n


def steady(n: int) -> int:
    return n + 1


# `steady` cannot raise and `positive` can: the sum of both can.
def both(n: int) -> int:
    return steady(n) + positive(n)


def test_one_of_two_raises() -> None:
    assert both(1) == 3
    try:
        both(-1)
        assert False
    except ValueError as e:
        assert str(e) == "negative"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_text_beside_an_enum, test_text_beside_an_enum.__name__)
    registry.add_test_method(test_unreachable_yield, test_unreachable_yield.__name__)
    registry.add_test_method(test_name_in_a_wrapper, test_name_in_a_wrapper.__name__)
    registry.add_test_method(test_names_over_builtins, test_names_over_builtins.__name__)
    registry.add_test_method(test_one_of_two_raises, test_one_of_two_raises.__name__)
