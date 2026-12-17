# natpy-test: kind=error expect=error error-stage=check
# summary: `Base.__init__(obj, ...)` on an object other than the method's own receiver re-runs a constructor over live state -- rejected; only Base.__init__(self, ...) is accepted
# expect-error: re-runs a constructor over an existing object
from __future__ import annotations


class Base:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def reset(b: Base) -> None:
    Base.__init__(b, 0)


def __main__() -> int:
    reset(Base(3))
    return 0
