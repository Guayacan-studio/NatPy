# natpy-test: kind=error expect=error error-stage=check
# summary: `typing.SupportsIndex` is an ordinary interface (unions.md) -- an
#   `int` is never implicitly boxed into it, so a plain `int` argument into a
#   parameter typed only `SupportsIndex` (no `int` arm) is a plain type error,
#   exactly like passing an `int` where any other unrelated interface is
#   declared
# expect-error: 'int' is not assignable to '_SupportsIndex'
from __future__ import annotations
from typing import SupportsIndex


def as_index(i: SupportsIndex) -> int:
    return i.__index__()


def __main__() -> int:
    print(as_index(3))
    return 0
