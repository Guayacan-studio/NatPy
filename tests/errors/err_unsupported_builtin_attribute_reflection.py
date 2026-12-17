# natpy-test: kind=error expect=error error-stage=check
# summary: getattr/setattr/delattr/hasattr are rejected by name -- attribute access by runtime name needs reflection
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's unsupported_builtin_reason
# expect-error: 'getattr' is not supported by NatPy
# expect-error: 'setattr' is not supported by NatPy
# expect-error: 'delattr' is not supported by NatPy
# expect-error: 'hasattr' is not supported by NatPy
from __future__ import annotations


class Box:
    v: int

    def __init__(self) -> None:
        self.v = 1


def __main__() -> int:
    b = Box()
    x = getattr(b, "v")
    setattr(b, "v", 2)
    delattr(b, "v")
    if hasattr(b, "v"):
        return 1
    return 0
