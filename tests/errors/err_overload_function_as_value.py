# natpy-test: kind=error expect=error
# summary: an @overload-declared function is several C++ functions; capturing
#          it as a value needs an exact Callable[[...], R] target so the
#          checker can select which one (unions.md) -- a bare, unannotated
#          use still has nothing to select against
# expect-error: 'double' is declared with @overload and cannot be used as a value
from __future__ import annotations

from typing import overload


@overload
def double(x: int) -> int: ...
@overload
def double(x: str) -> str: ...
def double(x: int | str) -> int | str:
    return x + x


def __main__() -> int:
    c = double
    print(c)
    return 0
