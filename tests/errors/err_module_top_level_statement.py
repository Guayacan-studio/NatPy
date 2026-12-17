# natpy-test: kind=error expect=error
# summary: a bare expression statement at module top level is rejected --
#          module top level is declarations-only (modules.md §6)
# expect-error: not allowed at module top level
from __future__ import annotations


def greet() -> str:
    return "hi"


print(greet())
