# natpy-test: kind=error expect=error error-stage=check
# summary: call-site explicit generics (`f[T1,...](args)`, known-gaps.md gap
#   #3) with the wrong number of explicit type arguments -- `first[T]` has
#   exactly one type parameter, so `first[int, str](xs)` (two) must be a
#   clean compile-time error, not a crash or silent misbehavior
# exercises: sema/checker.cpp's type_of_explicit_generic_call arity check
# expect-error: expects 1 explicit type argument(s), got 2
from __future__ import annotations


def first[T](seq: list[T]) -> T:
    return seq[0]


def __main__() -> int:
    xs: list[int] = [1, 2, 3]
    x = first[int, str](xs)
    return 0
