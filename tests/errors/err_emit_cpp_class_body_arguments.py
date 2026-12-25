# natpy-test: kind=error expect=error
# summary: a class body's `__emit_cpp__` declares members, so it takes no argument and no option
# expect-error: __emit_cpp__() in a class body declares C++ members: it takes the text alone
from __future__ import annotations

from natpy import __emit_cpp__


class Box:
    __emit_cpp__("int64_t _n = 0;", stores=False)


def __main__() -> int:
    return 0
