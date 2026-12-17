# natpy-test: kind=error expect=error error-stage=check
# summary: vars/dir/globals/locals are rejected by name -- there are no runtime namespaces
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's unsupported_builtin_reason
# expect-error: 'vars' is not supported by NatPy
# expect-error: 'dir' is not supported by NatPy
# expect-error: 'globals' is not supported by NatPy
# expect-error: 'locals' is not supported by NatPy
from __future__ import annotations


def __main__() -> int:
    a = vars()
    b = dir()
    c = globals()
    d = locals()
    return 0
