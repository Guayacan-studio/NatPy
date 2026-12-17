# natpy-test: kind=error expect=error error-stage=check
# summary: exit/quit are rejected by name -- use sys.exit or return from __main__
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's unsupported_builtin_reason
# expect-error: 'exit' is not supported by NatPy
# expect-error: 'quit' is not supported by NatPy
from __future__ import annotations


def __main__() -> int:
    if 1 > 2:
        exit(1)
    quit()
    return 0
