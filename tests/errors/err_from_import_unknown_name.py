# natpy-test: kind=error expect=error
# summary: importing a name its module does not declare is an error (CPython's ImportError), not a silently
#   accepted phantom type that only fails later as undeclared C++
# exercises: 03-semantics/modules.md
# expect-error: cannot import name 'MutableMappingg' from 'typing'
from __future__ import annotations

from typing import MutableMappingg


def f(m: MutableMappingg[int, str]) -> int:
    return len(m)


def __main__() -> int:
    return 0
