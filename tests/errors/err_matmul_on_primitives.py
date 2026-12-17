# natpy-test: kind=error expect=error error-stage=check
# summary: int/float have no __matmul__ in CPython either (`2 @ 3` raises
#   TypeError there) -- deliberately excluded from checker.cpp's
#   type_of_binop_core numeric-primitive fallthrough so this is a compile
#   error here too, rather than being silently accepted as some other op
# exercises: 03-semantics/operators-dunders.md §1
# expect-error: no matching operator overload for 'int @ int'
from __future__ import annotations


def __main__() -> int:
    x: int = 2 @ 3
    return 0
