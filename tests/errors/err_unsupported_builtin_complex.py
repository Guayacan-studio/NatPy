# natpy-test: kind=error expect=error error-stage=check
# summary: complex is rejected by name -- there is no complex number type
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's unsupported_builtin_reason
# expect-error: 'complex' is not supported by NatPy
from __future__ import annotations


def __main__() -> int:
    z = complex(1, 2)
    return 0
