# natpy-test: kind=case expect=run
# summary: a decorator factory's constant arguments of every kind, given and defaulted, and a wrapper that reads attributes of other objects
from __future__ import annotations

from functools import wraps
from typing import Callable

from test_registry import ITestRegistry

log: list[str] = []


class Label:
    text: str

    def __init__(self) -> None:
        self.text = "label"


LABEL: Label = Label()


def recorded[**P, R](func: Callable[P, R] | None = None, *, scale: float = 0.5, shift: int = -2, name: str = "none", on: bool = True, limit: int | None = None) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            log.append(f"{LABEL.text} {actual.__name__} {scale} {shift} {name} {on} {limit} {len(args)}")
            return actual(*args, **kwargs)

        return wrapper

    if func is not None:
        return decorate(func)
    return decorate


@recorded
def bare(x: int) -> int:
    return x + 1


@recorded()
def called(x: int) -> int:
    return x + 2


@recorded(scale=-1.25, shift=7, name="seven", on=False, limit=3)
def given(x: int) -> int:
    return x + 3


@recorded(limit=None, scale=2.5)
def given_none(x: int) -> int:
    return x + 4


def test_factory_arguments() -> None:
    log.clear()
    assert [bare(1), called(1), given(1), given_none(1)] == [2, 3, 4, 5]
    assert log == [
        "label bare 0.5 -2 none True None 1",
        "label called 0.5 -2 none True None 1",
        "label given -1.25 7 seven False 3 1",
        "label given_none 2.5 -2 none True None 1",
    ]


def lenient[**P, R](func: Callable[P, R], *extra: int, note: int = 7, **more: int) -> Callable[P, R]:
    @wraps(func, updated=())
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        log.append(f"{func.__name__} {note}")
        return func(*args, **kwargs)

    return wrapper


def loose_factory[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual, *extra: int, k: int = 2):
        @wraps(actual)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            log.append(f"{actual.__name__} {n}")
            return actual(*args, **kwargs)

        return wrapper

    if func is not None:
        return decorate(func)
    else:
        return decorate
    return decorate


@lenient
def noted(x: int) -> int:
    return x * 2


@loose_factory(n=-True)
def negated(x: int) -> int:
    return x * 3


@loose_factory
def direct(x: int) -> int:
    return x * 4


def test_shapes_beyond_the_two_minimal_ones() -> None:
    log.clear()
    assert [noted(1), negated(1), direct(1)] == [2, 3, 4]
    assert log == ["noted 7", "negated -1", "direct 1"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_factory_arguments, test_factory_arguments.__name__)
    registry.add_test_method(test_shapes_beyond_the_two_minimal_ones, test_shapes_beyond_the_two_minimal_ones.__name__)
