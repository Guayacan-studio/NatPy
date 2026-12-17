# natpy-test: kind=error expect=error error-stage=check
# summary: `del x[i]` on a user class with only __getitem__, a Sequence/Mapping parameter, a type parameter bound to Sequence, a range and a frozenset is rejected -- none declares __delitem__
# exercises: 03-semantics/operators-dunders.md, 03-semantics/dunder-methods.md
# expect-error: cannot delete subscript: class 'RO' does not define '__delitem__'
# expect-error: cannot delete subscript: class '_Sequence' does not define '__delitem__'
# expect-error: cannot delete subscript: class '_Mapping' does not define '__delitem__'
# expect-error: cannot delete subscript: class 'range' does not define '__delitem__'
# expect-error: cannot delete subscript: class 'frozenset' does not define '__delitem__'
from __future__ import annotations

from typing import Mapping, Sequence


class RO:
    def __getitem__(self, i: int) -> int:
        return i


def delete(s: Sequence[int], m: Mapping[str, int], fs: frozenset[int]) -> None:
    del s[0]
    del m["a"]
    del fs[0]
    r = range(3)
    del r[0]
    ro = RO()
    del ro[0]


def delete_bound[T: Sequence[int]](seq: T) -> None:
    del seq[0]


def __main__() -> int:
    return 0
