# natpy-test: kind=error expect=error
# summary: a non-nullable reference parameter cannot default to None
# expect-error: default
from __future__ import annotations


class MC:
    pass


def f(x: MC = None) -> None:   # MC -> Ref<MC> (non-nullable); = None is rejected
    pass
