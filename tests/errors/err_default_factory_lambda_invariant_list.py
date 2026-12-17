# natpy-test: kind=error expect=error
# summary: a default_factory lambda body is typed against the field's annotated type, so returning an existing list[Left] for a list[Base] field is rejected as invariant
# expect-error: type parameter 'T' of 'list' is invariant
from __future__ import annotations
from dataclasses import dataclass, field


class Base:
    pass


class Left(Base):
    pass


LEFTS: list[Left] = [Left()]


@dataclass
class Holder:
    items: list[Base] = field(default_factory=lambda: LEFTS)


def __main__() -> int:
    return len(Holder().items)
