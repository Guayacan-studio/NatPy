# natpy-test: kind=error expect=error error-stage=check
# summary: eval/exec/compile are rejected by name -- there is no runtime compiler
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's unsupported_builtin_reason
# expect-error: 'eval' is not supported by NatPy
# expect-error: 'exec' is not supported by NatPy
# expect-error: 'compile' is not supported by NatPy
from __future__ import annotations


def __main__() -> int:
    a = eval("1 + 1")
    exec("pass")
    c = compile("1", "<s>", "eval")
    return 0
