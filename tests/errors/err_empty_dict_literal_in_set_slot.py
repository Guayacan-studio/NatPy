# natpy-test: kind=error expect=error
# summary: `{}` is an empty dict, never an empty set -- Python has no empty-set literal
# expect-error: is an empty dict, not an empty set
from __future__ import annotations


def __main__() -> int:
    tags: set[int] = {}
    return len(tags)
