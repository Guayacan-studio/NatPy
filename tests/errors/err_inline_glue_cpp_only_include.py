# natpy-test: kind=error expect=error
# summary: an @__inline__ body holding __emit_cpp__ glue is compiled into every includer of the header, which does not include a
#          cpp_only (default) __cpp_include__ header of its module or class
# expect-error: 'to_char' is @__inline__ and holds __emit_cpp__ glue, but the module declares cpp_only __cpp_include__ header(s) '<cctype>', '<cstdlib>'
# expect-error: 'Box.peek' is @__inline__ and holds __emit_cpp__ glue, but the module declares cpp_only __cpp_include__ header(s) '<cctype>', '<cstdlib>'
from __future__ import annotations

from natpy import __cpp_include__, __emit_cpp__, __inline__

__cpp_include__('<cctype>')


@__inline__
def to_char(x: int) -> int:
    return __emit_cpp__[int]('std::toupper(x)')


@__cpp_include__('<cstdlib>')
class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    @__inline__
    def peek(self) -> int:
        return __emit_cpp__[int]('std::labs(this->v)')


def __main__() -> int:
    return to_char(97) + Box(1).peek()
