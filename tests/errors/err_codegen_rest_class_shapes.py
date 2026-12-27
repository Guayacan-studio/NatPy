# natpy-test: kind=error expect=error error-stage=resolve
# summary: a class that is no value type cannot derive from one
# expect-error: class 'Handle' cannot inherit from value type 'Flat' -- make it a @value_type too
from __future__ import annotations

from natpy import value_type


@value_type
class Flat:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


class Handle(Flat):
    pass


def __main__() -> int:
    return Handle(1).x
