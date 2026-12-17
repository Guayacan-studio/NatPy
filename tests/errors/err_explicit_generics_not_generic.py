# natpy-test: kind=error expect=error error-stage=check
# summary: call-site explicit generics (`f[T1,...](args)`, known-gaps.md gap
#   #3) subscripting an ORDINARY (non-generic) function -- `ordinary_fn` has
#   no type parameters at all, so `ordinary_fn[int](x)` must be a clean
#   compile-time error distinguishing this from the legitimate
#   `Box[int](5)`-constructor-call shape (subscripting a *class*, not a
#   function), not a crash or a silent misinterpretation as some other
#   subscript form
# exercises: sema/checker.cpp's type_of_explicit_generic_call's
#   empty-type_params guard
# expect-error: is not generic
from __future__ import annotations


def ordinary_fn(x: int) -> int:
    return x + 1


def __main__() -> int:
    y = ordinary_fn[int](5)
    return 0
