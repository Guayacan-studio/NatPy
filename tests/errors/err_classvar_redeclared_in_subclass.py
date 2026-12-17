# natpy-test: kind=error expect=error error-stage=check
# summary: a subclass redeclaring a base's ClassVar would shadow it in CPython, which NatPy's statically resolved reads cannot follow -- rejected
# expect-error: class variable 'Sub.limit' redeclares 'Base.limit' of a base class
from __future__ import annotations

from typing import ClassVar


class Base:
    limit: ClassVar[int] = 3


class Sub(Base):
    limit: ClassVar[int] = 4


def __main__() -> int:
    return Sub.limit
