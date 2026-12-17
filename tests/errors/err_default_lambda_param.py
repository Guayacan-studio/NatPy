# natpy-test: kind=error expect=error error-stage=check
# summary: a lambda parameter default is a NatPy diagnostic, never a C++ error
# expect-error: a lambda parameter cannot have a default value
from __future__ import annotations


def __main__() -> int:
    h = lambda x, y=2: x + y
    return h(1)
