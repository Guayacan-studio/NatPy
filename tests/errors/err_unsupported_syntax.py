# natpy-test: kind=error expect=error error-stage=parse
# summary: syntax NatPy has no lowering for is rejected up front instead of being dropped or rewritten --
#          an import or a class declared inside a function
# exercises: 03-semantics/modules.md
# expect-error: imports are only allowed at module level
# expect-error: a class cannot be declared inside a function
from __future__ import annotations


def local_import() -> float:
    import math
    return math.sqrt(4.0)


def local_class() -> int:
    class Inner:
        v: int

        def __init__(self) -> None:
            self.v = 5

    return Inner().v


def __main__() -> int:
    return 0
