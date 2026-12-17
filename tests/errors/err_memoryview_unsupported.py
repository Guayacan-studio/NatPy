# natpy-test: kind=error expect=error error-stage=check
# summary: memoryview is excluded by design (scope-triage category d) and must be a NatPy diagnostic, not a C++ error
# expect-error: 'memoryview' is not supported by NatPy
from __future__ import annotations




def __main__() -> int:
    m = memoryview(b"abc")
    return 0
