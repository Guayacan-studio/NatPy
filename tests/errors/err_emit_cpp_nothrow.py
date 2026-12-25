# natpy-test: kind=error expect=error
# summary: glue declared nothrow=True whose text visibly throws
# expect-error: this __emit_cpp__() is declared nothrow=True but calls
from __future__ import annotations

from natpy import __emit_cpp__


def __main__() -> int:
    __emit_cpp__("throw 1;", nothrow=True)
    return 0
