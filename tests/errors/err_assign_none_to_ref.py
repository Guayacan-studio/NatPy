# natpy-test: kind=error expect=error
# summary: assigning None to a non-nullable reference is rejected
# expect-error: None
from __future__ import annotations


class A:
    pass


a: A = None   # A is non-nullable; None requires the type `A | None`
