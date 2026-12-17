# natpy-test: kind=error expect=error error-stage=check
# summary: __import__ is rejected by name -- imports are resolved at compile time
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's unsupported_builtin_reason
# expect-error: '__import__' is not supported by NatPy
from __future__ import annotations


def __main__() -> int:
    m = __import__("os")
    return 0
