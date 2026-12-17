# natpy-test: kind=error expect=error
# summary: a parameter default is typed against its annotation, so only the literal branch of a ternary retargets; a non-literal branch stays subject to list invariance
# expect-error: type parameter 'T' of 'list' is invariant
from __future__ import annotations


class Base:
    pass


class Left(Base):
    pass


LEFTS: list[Left] = [Left()]
FLAG: bool = True


def size(xs: list[Base] = [Left()] if FLAG else LEFTS) -> int:
    return len(xs)


def __main__() -> int:
    return size()
