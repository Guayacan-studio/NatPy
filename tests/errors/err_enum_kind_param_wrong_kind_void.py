# natpy-test: kind=error expect=error
# summary: enum-kind bound conformance is checked on a `-> None` callee too, which never reaches return-type inference
# expect-error: cannot assign 'Kind' to 'Mode'
from __future__ import annotations
from enum import StrEnum, IntEnum, auto


class Mode(StrEnum):
    M0 = auto()


class Kind(IntEnum):
    K0 = auto()


def show(v: Mode) -> None:
    print(v.value)


def __main__() -> int:
    show(Kind.K0)
    return 0
