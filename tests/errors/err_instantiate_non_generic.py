# natpy-test: kind=error expect=error
# summary: @__instantiate__ names explicit instantiations of a class template, so it is rejected on a class
#   without type parameters.
# exercises: 04-compiler-internals/cpp-glue.md (@__instantiate__)
# expect-error: @__instantiate__ applies to a generic class only
from __future__ import annotations
from natpy import __instantiate__


@__instantiate__("int64_t")
class Plain:
    value: int

    def __init__(self) -> None:
        self.value = 1


def __main__() -> int:
    return Plain().value - 1
