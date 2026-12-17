# natpy-test: kind=error expect=error
# summary: a frozenset[T] has no mutator at all -- it is a sibling of set[T], not a
#          subclass of it (collections.md §7), so `.add` is a compile-time error
# expect-error: is not supported on frozenset[T]
from __future__ import annotations

fs: frozenset[int] = frozenset()

def __main__() -> int:
    fs.add(1)   # frozenset has no mutators; this must be rejected at compile time
    return 0
