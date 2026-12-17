# natpy-test: kind=error expect=error
# summary: a cpp_only __cpp_include__ on a class alone (no module-level include) blocks @__inline__ glue in a free function of
#          the module, since every cpp_only header lands in the .cpp; the glue of a generic class's @__inline__ method is not
#          checked, that class being header-only
# expect-error: 'tau' is @__inline__ and holds __emit_cpp__ glue, but the module declares cpp_only __cpp_include__ header(s) '<numbers>'
from __future__ import annotations

from natpy import __cpp_include__, __emit_cpp__, __inline__


@__cpp_include__('<numbers>')
class Consts:
    pass


@__inline__
def tau() -> int:
    return __emit_cpp__[int]('static_cast<int64_t>(std::numbers::pi)')


class Holder[T]:
    @__inline__
    def size(self) -> int:
        return __emit_cpp__[int]('0')


def __main__() -> int:
    return tau()
