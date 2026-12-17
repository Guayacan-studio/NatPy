# natpy-test: kind=error expect=error error-stage=check
# summary: a default value containing an assignment expression is a NatPy diagnostic, never a C++ error
# expect-error: unsupported default value expression
from __future__ import annotations


def f(x: int = (y := 3)) -> int:
    return x


def __main__() -> int:
    return f()
