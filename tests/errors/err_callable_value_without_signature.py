# natpy-test: kind=error expect=error error-stage=check
# summary: function values with no signature to be used at, calls of an `object`, objects whose __call__ does not fit,
#   and attributes a function does not have
# expect-error: 'max' is generic, so as a value it needs the signature to use it at
# expect-error: 'min' is generic, so as a value it needs the signature to use it at
# expect-error: 'all' is generic, so as a value it needs the signature to use it at
# expect-error: 'first' is generic, so as a value it needs the signature to use it at
# expect-error: 'object' object is not callable: the static type names no signature to call it with
# expect-error: cannot convert 'Callable[[int], str]' to 'Callable[[str], str]'
# expect-error: cannot convert 'Callable[[int], str]' to 'Callable[[int], int]'
# expect-error: 'function' object has no attribute 'calls'
# expect-error: 'function' object has no attribute 'reset'
from __future__ import annotations

from typing import Callable


def first[T](xs: list[T]) -> T:
    return xs[0]


class Speaker:
    def __call__(self, x: int) -> str:
        return "a"


def run(f: Callable[[str], str]) -> str:
    return f("a")


def f(xs: list[bool], every: bool) -> None:
    a = max
    b = {"min": min}
    c = all if every else any
    d = first
    for g in (lambda: int("4"), lambda: "abc"[1], lambda: 2.5):
        print(g())


def h(o: object) -> None:
    o()
    run(Speaker())
    x: Callable[[int], int] = Speaker()
    print(run.calls)
    run.reset()
