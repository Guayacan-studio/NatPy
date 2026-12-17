# natpy-test: kind=error expect=error error-stage=check
# summary: aiter/anext are rejected by name -- async iteration is not implemented
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's unsupported_builtin_reason
# expect-error: 'aiter' is not supported by NatPy
# expect-error: 'anext' is not supported by NatPy
from __future__ import annotations


def __main__() -> int:
    a = aiter(1)
    b = anext(a)
    return 0
