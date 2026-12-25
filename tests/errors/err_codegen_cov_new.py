# natpy-test: kind=error expect=error error-stage=resolve
# summary: `__new__` has no place in NatPy's construction: rejected rather than left to the C++ compiler
# expect-error: 'E.__new__' would never be called
from __future__ import annotations


class E:
    def __new__(cls) -> E:
        return super().__new__(cls)


def __main__() -> int:
    E()
    return 0
