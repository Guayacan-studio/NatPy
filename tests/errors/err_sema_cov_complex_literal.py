# natpy-test: kind=error expect=error
# summary: a complex literal is rejected where it stands: NatPy has no complex type (scope-triage.md)
# expect-error: complex numbers are not supported
from __future__ import annotations


def __main__() -> int:
    text: str = 1j
    print(text)
    return 0
