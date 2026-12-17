# natpy-test: kind=error expect=error error-stage=check
# summary: breakpoint/help/input are rejected by name -- no debugger hook, help system or interactive input
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's unsupported_builtin_reason
# expect-error: 'breakpoint' is not supported by NatPy
# expect-error: 'help' is not supported by NatPy
# expect-error: 'input' is not supported by NatPy
from __future__ import annotations


def __main__() -> int:
    breakpoint()
    help(1)
    s = input("> ")
    return 0
