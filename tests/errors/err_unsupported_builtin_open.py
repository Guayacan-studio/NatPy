# natpy-test: kind=error expect=error error-stage=check
# summary: open is rejected by name -- no builtin open (the message points at io.open)
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's unsupported_builtin_reason
# expect-error: 'open' is not supported by NatPy
# expect-error: from io import open
from __future__ import annotations


def __main__() -> int:
    f = open("x.txt")
    return 0
