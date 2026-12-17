# natpy-test: kind=error expect=error error-stage=check
# summary: `id()` needs an object with identity -- an int, float, bool, tuple or enum member is a copied value, and the diagnostic says what to do instead
# exercises: 05-stdlib/builtins.md
# expect-error: id() needs an object with identity
# expect-error: is a value that is copied, not shared
from __future__ import annotations
from enum import Enum


class Color(Enum):
    RED = 1


def __main__() -> int:
    n = 3
    pair = (1, 2)
    return id(n) + id(pair) + id(Color.RED)
