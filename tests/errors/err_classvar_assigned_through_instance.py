# natpy-test: kind=error expect=error error-stage=check
# summary: assigning a ClassVar through an instance would give CPython an instance attribute shadowing it -- rejected, as mypy rejects it
# expect-error: cannot assign class variable 'count' through an instance
from __future__ import annotations

from typing import ClassVar


class Tally:
    count: ClassVar[int] = 0

    def bump(self) -> None:
        self.count = self.count + 1


def __main__() -> int:
    Tally().bump()
    return 0
