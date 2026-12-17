# natpy-test: kind=error expect=error error-stage=check
# summary: isinstance() cannot be passed as a value -- its second argument is a type reference, not a value
# expect-error: its second argument is a type reference, not a value
from __future__ import annotations
from typing import Callable


# Unlike the unary intrinsics (len/abs/str/...), isinstance() takes a value
# *and* a type reference, so no lambda over ordinary values stands in for
# it -- there is nothing for a `Callable` slot to adapt it to.
def f() -> None:
    check: Callable[[int], bool] = isinstance
    print(check(1))
