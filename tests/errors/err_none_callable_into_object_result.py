# natpy-test: kind=error expect=error
# summary: a function value must fit its Callable slot: a `-> None` result is None, which the non-nullable
#          `object` cannot hold (nullability.md), a *args function has no fixed signature, and a slot passing
#          fewer arguments needs the rest to have defaults
# expect-error: a '-> None' result is None, which the non-nullable 'object' cannot hold
# expect-error: 'va' collects *args or **kwargs, so it has no fixed Callable signature
# expect-error: 'needs_two' takes 2 parameters, the slot passes 1
from __future__ import annotations

from typing import Callable


def run(f: Callable[[], object]) -> None:
    f()


def side() -> None:
    pass


def __main__() -> int:
    run(side)
    return 0


def va(*xs: int) -> int:
    return len(xs)


def needs_two(a: int, b: int) -> int:
    return a + b


def use_values() -> None:
    f: Callable[[int, int], int] = va
    g: Callable[[int], int] = needs_two
