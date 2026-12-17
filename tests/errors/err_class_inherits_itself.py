# natpy-test: kind=error expect=error
# summary: a class that inherits from itself, directly or through another class, is a diagnostic; the base-chain
#   walks in later passes used to recurse until the process crashed
# exercises: 01-type-system/classes-inheritance.md
# expect-error: inherits from itself
from __future__ import annotations


class Loop(Loop):
    def f(self) -> int:
        return 1


class Ping(Pong):
    def f(self) -> int:
        return 2


class Pong(Ping):
    def f(self) -> int:
        return 3


def __main__() -> int:
    return Loop().f()
