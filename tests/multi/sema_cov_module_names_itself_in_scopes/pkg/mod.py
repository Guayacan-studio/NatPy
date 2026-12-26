# Imports a sibling by its full name, which binds `pkg`, and reaches its own names through it from every kind of scope.
from collections.abc import Callable

import pkg.other

LIMIT: int = 3
total: int = 0
twice: Callable[[int], int] = lambda k: pkg.mod.plus(k) + k


def plus(n: int) -> int:
    return n + pkg.mod.LIMIT


class C:
    x: int = 2

    def get(self) -> int:
        return pkg.mod.plus(self.x)


def limits() -> list[int]:
    global LIMIT
    return [pkg.mod.LIMIT + k for k in [1, 2]]


def count() -> int:
    global total
    total += pkg.other.one()
    return total
