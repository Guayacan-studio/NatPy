# natpy-test: kind=error expect=error
# summary: a module-level `__cpp_include__(...)` statement needs one string-literal header name
#          (cpp-glue.md); a computed header is rejected rather than silently dropped
# expect-error: __cpp_include__() takes one string-literal header name
from __future__ import annotations

from natpy import __cpp_include__

_HEADER: str = "<vector>"

__cpp_include__(_HEADER)


def __main__() -> int:
    return 0
