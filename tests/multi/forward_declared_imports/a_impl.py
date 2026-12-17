# The declaring module of `Z`, which `a` re-exports: a header that mentions `Z` names this module, not `a`.
from __future__ import annotations


class Z:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def inc(self) -> int:
        self.n += 1
        return self.n
