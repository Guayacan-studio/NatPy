from __future__ import annotations

import util
from util import count
from util import total as grand


class Tally:
    total: int

    def __init__(self) -> None:
        self.total = 1

    def count(self, n: int) -> int:
        return count(n) + 1

    def grand(self, n: int) -> int:
        return grand(n) + self.total

    def qualified(self, n: int) -> int:
        return util.count(n) + util.total(n)

    @staticmethod
    def total_of(n: int) -> int:
        return grand(n)


class Sub(Tally):
    def count(self, n: int) -> int:
        return count(n) * 10


def __main__() -> int:
    t = Tally()
    assert t.count(5) == 11
    assert t.grand(1) == 1002
    assert t.qualified(1) == 2 + 1001
    assert Tally.total_of(2) == 1002
    assert count(3) == 6
    assert Sub().count(2) == 40
    return 0
