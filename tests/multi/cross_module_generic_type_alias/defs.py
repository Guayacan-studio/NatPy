# `cross_module_generic_type_alias`: defines PEP 695 generic `type` aliases
# (type Pair[T] = tuple[T, T]) that the entry module imports and uses.
from __future__ import annotations

type Pair[T] = tuple[T, T]
type Triple[T] = tuple[T, T, T]


def make_pair(x: int, y: int) -> Pair[int]:
    return (x, y)
