# natpy-test: kind=error expect=error error-stage=resolve
# summary: a union parameter expands __init__ into several C++ constructors-by-overload; a keyword-only parameter in that signature is rejected, never a C++ error
# exercises: 01-type-system/unions.md
# expect-error: keyword-only parameter 'flag' in an overloaded signature
from __future__ import annotations


class Box:
    value: int

    def __init__(self, x: int | str, *, flag: bool = False) -> None:
        self.value = 1


def __main__() -> int:
    b = Box(1)
    return 0
