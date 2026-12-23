# natpy-test: kind=error expect=error error-stage=check
# summary: a function's type argument its arguments fixed is not widened to the slot's (`sorted` would order by `object`)
# expect-error: cannot convert 'list[str]' to 'list[object]'
from __future__ import annotations


def names() -> list[str]:
    return ["b", "a"]


def __main__() -> int:
    xs: list[object] = sorted(names())
    return len(xs)
