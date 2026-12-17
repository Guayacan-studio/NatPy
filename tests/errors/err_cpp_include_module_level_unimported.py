# natpy-test: kind=error expect=error
# summary: a module-level `__cpp_include__(...)` statement requires `from natpy import __cpp_include__`
#          like every other cpp-glue primitive (cpp-glue.md)
# expect-error: '__cpp_include__' is used without 'from natpy import __cpp_include__'
from __future__ import annotations

import natpy

__cpp_include__("<vector>")  # type: ignore[name-defined]  # noqa: F821


def __main__() -> int:
    return 0
