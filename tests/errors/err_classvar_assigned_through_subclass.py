# natpy-test: kind=error expect=error error-stage=check
# summary: `Sub.x = v` for a ClassVar declared on a base would give CPython a separate Sub.x -- rejected, assign it through the declaring class
# expect-error: assign the class variable through the class that declares it ('Base.limit = ...')
from __future__ import annotations

from typing import ClassVar


class Base:
    limit: ClassVar[int] = 3


class Sub(Base):
    pass


def __main__() -> int:
    Sub.limit = 4
    return 0
