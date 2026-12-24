# natpy-test: kind=error expect=error error-stage=check
# summary: a lambda building a list of values its calls give different types, and an assignment to an exception's args
# expect-error: the calls of this lambda give 'n' values of different types
# expect-error: an exception's 'args' cannot be assigned
from __future__ import annotations


class Coded(Exception):
    def __init__(self, code: int, extra: str) -> None:
        super().__init__(code)
        self.args = (extra,)


def __main__() -> int:
    mk = lambda n: [n]
    print(mk(1), mk("a"), Coded(1, "q"))
    return 0
