# natpy-test: kind=error expect=error error-stage=check
# summary: copyright/credits/license are rejected by name -- site-module constants are not provided
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's unsupported_builtin_reason
# expect-error: 'copyright' is not supported by NatPy
# expect-error: 'credits' is not supported by NatPy
# expect-error: 'license' is not supported by NatPy
from __future__ import annotations


def __main__() -> int:
    copyright()
    credits()
    license()
    return 0
