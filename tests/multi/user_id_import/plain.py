# A module with no `id` of its own: the builtin applies.
from __future__ import annotations


class Thing:
    pass


def same(a: Thing) -> bool:
    return id(a) == id(a)
