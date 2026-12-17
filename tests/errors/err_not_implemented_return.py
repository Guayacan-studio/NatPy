# natpy-test: kind=error expect=error error-stage=check
# summary: returning NotImplemented from an operator dunder (CPython's "try the other operand") has no static counterpart -- rejected with the alternatives, never emitted as an undeclared C++ name
# expect-error: cannot defer to the other operand by returning NotImplemented
from __future__ import annotations


class Ver:
    major: int

    def __init__(self, major: int) -> None:
        self.major = major

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Ver):
            return NotImplemented
        return self.major == other.major


def __main__() -> int:
    print(Ver(1) == Ver(1))
    return 0
