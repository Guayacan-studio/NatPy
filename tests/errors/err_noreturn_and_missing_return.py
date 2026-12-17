# natpy-test: kind=error expect=error error-stage=check
# summary: a function returning a value may not fall off its end (its C++ would have no value to return), a nested def neither; a NoReturn function may neither return nor reach its end
# expect-error: missing return statement: 'sign' can reach the end of its body without returning a value
# expect-error: missing return statement: 'first_even' can reach the end of its body without returning a value
# expect-error: missing return statement: 'inner' can reach the end of its body without returning a value
# expect-error: 'stop' is declared NoReturn but returns
# expect-error: 'halt' is declared NoReturn but can reach the end of its body
from __future__ import annotations
from typing import NoReturn


def sign(x: int) -> int:
    if x > 0:
        return 1
    elif x < 0:
        return -1


def first_even(xs: list[int]) -> int:
    for x in xs:
        if x % 2 == 0:
            return x


def outer() -> int:
    def inner(x: int) -> str:
        if x:
            return "x"

    return len(inner(1))


def stop(flag: bool) -> NoReturn:
    if flag:
        return
    raise ValueError("stop")


def halt(flag: bool) -> NoReturn:
    if flag:
        raise ValueError("halt")


def __main__() -> int:
    return 0
