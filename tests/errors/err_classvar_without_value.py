# natpy-test: kind=error expect=error error-stage=resolve
# summary: a ClassVar has no per-instance storage, so it needs its value in the class body
# expect-error: class variable 'size' needs a value in the class body
from __future__ import annotations

from typing import ClassVar


class Grid:
    size: ClassVar[int]


def __main__() -> int:
    return 0
