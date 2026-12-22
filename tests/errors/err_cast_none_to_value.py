# natpy-test: kind=error expect=error error-stage=check
# summary: `cast(T, None)` with a non-nullable T is a check error for a value and for a reference type alike
# exercises: 01-type-system/value-vs-reference.md §6
# expect-error: cannot cast None to 'int'; cast to 'int | None' or remove the cast
# expect-error: cannot cast None to 'Box'; cast to 'Box | None' or remove the cast

from __future__ import annotations
from typing import cast


class Box:
    pass


def __main__() -> int:
    ok = cast(int | None, None)
    n = cast(int, None)
    b = cast(Box, None)
    print(ok, n, b)
    return 0
