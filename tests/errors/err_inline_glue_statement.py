# natpy-test: kind=error expect=error
# summary: the glue of an @__inline__ body counts as a statement too; a generic body lives in the header anyway, and a body
#          without glue needs no header
# exercises: 04-compiler-internals/cpp-glue.md
# expect-error: 'reset' is @__inline__ and holds __emit_cpp__ glue, but the module declares cpp_only __cpp_include__ header(s) '<cctype>'
from __future__ import annotations

from natpy import __cpp_include__, __emit_cpp__, __inline__

__cpp_include__('<cctype>')


@__inline__
def reset(x: int) -> None:
    __emit_cpp__('(void)x;')


@__inline__
def keep[T](x: T) -> None:
    __emit_cpp__('(void)x;')


@__inline__
def one() -> int:
    return 1


def __main__() -> int:
    return 0
