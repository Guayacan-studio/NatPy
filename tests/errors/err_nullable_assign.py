# natpy-test: kind=error expect=error error-stage=check
# summary: assigning an un-narrowed `T | None` value to a non-nullable attribute is a compile-time error
# expect-error: value may be None: 'int | None' assigned to a non-nullable target of type 'int'
from __future__ import annotations


class C:
    f: int

    def __init__(self) -> None:
        self.f = 0


def g(c: C, maybe: int | None) -> None:
    c.f = maybe
