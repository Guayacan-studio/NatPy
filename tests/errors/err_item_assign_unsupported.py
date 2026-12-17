# natpy-test: kind=error expect=error error-stage=check
# summary: item assignment on a user class with only __getitem__, a Sequence/Mapping parameter, a range and a frozenset is rejected -- none declares __setitem__
# exercises: 03-semantics/operators-dunders.md, 03-semantics/dunder-methods.md
# expect-error: 'RO' object does not support item assignment
# expect-error: '_Sequence[int]' object does not support item assignment
# expect-error: '_Mapping[str, int]' object does not support item assignment
# expect-error: 'range' object does not support item assignment
# expect-error: 'frozenset[int]' object does not support item assignment
from __future__ import annotations

from typing import Mapping, Sequence


class RO:
    def __getitem__(self, i: int) -> int:
        return i


def assign(s: Sequence[int], m: Mapping[str, int], fs: frozenset[int]) -> None:
    s[0] = 1
    m["a"] = 1
    fs[0] = 1
    r = range(3)
    r[0] = 1
    ro = RO()
    ro[0] = 1


def __main__() -> int:
    return 0
