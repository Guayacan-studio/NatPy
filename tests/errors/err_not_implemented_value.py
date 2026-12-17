# natpy-test: kind=error expect=error error-stage=check
# summary: `return NotImplemented` (a CPython builtin NatPy does not provide) is a clean check-stage diagnostic, not an undeclared C++ identifier
# expect-error: 'NotImplemented' is not supported
from __future__ import annotations


class P:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def __eq__(self, o: object) -> bool:
        if not isinstance(o, P):
            return NotImplemented
        return self.x == o.x


def __main__() -> int:
    return 0 if P(1) == P(1) else 1
