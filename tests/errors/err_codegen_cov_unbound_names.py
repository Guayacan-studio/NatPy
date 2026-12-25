# natpy-test: kind=error expect=error error-stage=check
# summary: an augmented assignment and a `del` read their name: one that no path, or not every path, has bound is
#   rejected like any other read
# expect-error: local variable 'w' referenced before assignment
# expect-error: local variable 'k' referenced before assignment
# expect-error: local variable 'm' is possibly unbound
from __future__ import annotations


def never_bound(a: int) -> int:
    w += [a]
    return 1


def deleted_twice(a: int) -> int:
    k = 1
    del k
    del k
    return a


def bound_in_one_arm(a: int) -> int:
    if a > 1:
        m = 2
    m += 1
    return m


def __main__() -> int:
    return never_bound(1)
