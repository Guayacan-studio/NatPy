# natpy-test: kind=error expect=error
# summary: a conditional expression of callables with no slot is the Callable both arms are; arms whose results meet
#          only at `object`, or whose parameters differ, have none and need an annotated target
# exercises: 03-semantics/functions-and-calls.md
# expect-error: the branches are callables of different signatures ('Callable[[], int]' and 'Callable[[], str]') with no common Callable type -- annotate the target
# expect-error: the branches are callables of different signatures ('Callable[[int], int]' and 'Callable[[], int]') with no common Callable type
from __future__ import annotations


def count() -> int:
    return 1


def name() -> str:
    return "n"


def twice(k: int) -> int:
    return 2 * k


def pick(flag: bool) -> int:
    f = count if flag else name
    g = twice if flag else (lambda: 3)
    return 0


def __main__() -> int:
    return pick(True)
