# natpy-test: kind=error expect=error error-stage=check
# summary: a lambda given to a generic function whose other arguments, and the slot its result flows into, do not say
#   what the lambda takes
# expect-error: cannot infer the type of the lambda parameter 'u': no other argument of 'by_field' says what 'T' is
# expect-error: cannot infer the type of the lambda parameter 'n': no other argument of 'through' says what 'T' is
from __future__ import annotations

from collections.abc import Callable


def by_field[T, V](get: Callable[[T], V], want: V) -> Callable[[T], bool]:
    return lambda x: get(x) == want


def through[T, V](get: Callable[[T], V]) -> Callable[[T], V]:
    return get


def __main__() -> int:
    p = by_field(lambda u: u.age, 30)
    q = through(lambda n: 1)
    return 0
