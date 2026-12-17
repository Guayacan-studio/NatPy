# natpy-test: kind=error expect=error
# summary: int() on a plain Enum member is rejected -- only IntEnum/StrEnum implicitly convert
# expect-error: not 'Sym'
from __future__ import annotations
from enum import Enum, auto


class Sym(Enum):
    S0 = auto()


def __main__() -> int:
    return int(Sym.S0)
