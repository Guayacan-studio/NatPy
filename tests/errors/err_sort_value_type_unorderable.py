# natpy-test: kind=error expect=error error-stage=check
# summary: sorting @value_type records that have no '<' (no __lt__, no order=True) is CPython's TypeError, caught
#   statically -- list.sort() and sorted() with no key (or key=None), a tuple holding such a record, and a key
#   whose result is such a record; a key that returns an orderable field is accepted (list_sort_value_types.py)
# expect-error: '<' not supported between instances of 'P' and 'P': list.sort() compares the elements themselves -- pass 'key=' to order them by a field
# expect-error: '<' not supported between instances of 'P' and 'P': list.sort() compares the elements
# expect-error: '<' not supported between instances of 'P' and 'P': sorted() compares the elements
# expect-error: '<' not supported between instances of 'P' and 'P': list.sort() compares the results of its key, and 'P' has no '__lt__'
# expect-error: '<' not supported between instances of 'P' and 'P': sorted() compares the results of its key
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@dataclass(frozen=True)
@value_type
class P:
    x: float


def check(l: list[P]) -> None:
    pairs: list[tuple[int, P]] = [(1, P(1.0))]
    l.sort(key=lambda p: p.x)
    l.sort()
    l.sort(key=None, reverse=True)
    s = sorted(l)
    print(len(s))
    pairs.sort()
    l.sort(key=lambda p: p)
    t = sorted(l, key=lambda p: P(p.x))
    print(len(t))
