# Entry module: `from idlib import id` replaces the builtin for this module only.
from __future__ import annotations
from typing import Callable
from idlib import id
import plain


def apply(f: Callable[[int], int], v: int) -> int:
    return f(v)


def __main__() -> int:
    assert plain.same(plain.Thing())
    ordered = sorted([1, 2, 3], key=id, reverse=True)
    assert id(5) == 500
    assert ordered == [3, 2, 1]
    assert apply(id, 0) + 7 == 7
    return 0
