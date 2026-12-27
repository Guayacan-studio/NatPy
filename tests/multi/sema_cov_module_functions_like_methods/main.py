# Entry module: a module's function named like a dict's method is no view, and its class named like a builtin is not it.
from __future__ import annotations

import kinds
import names


def is_builtin_list(x: kinds.list) -> bool:
    return isinstance(x, list)


def __main__() -> int:
    a = {"a"}
    d = {"a": 1}
    assert names.keys() != a and a != names.items(d)
    assert not is_builtin_list(kinds.list())
    return 0
