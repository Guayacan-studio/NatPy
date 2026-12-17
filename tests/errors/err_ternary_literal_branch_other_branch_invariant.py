# natpy-test: kind=error expect=error
# summary: only the literal branch of a ternary retargets to the slot; a non-literal branch stays subject to list invariance
# expect-error: type parameter 'T' of 'list' is invariant
from __future__ import annotations


class Base:
    pass


class Left(Base):
    pass


def pick(flag: bool, other: list[Left]) -> int:
    xs: list[Base] = [Left()] if flag else other
    return len(xs)


def __main__() -> int:
    return pick(True, [])
