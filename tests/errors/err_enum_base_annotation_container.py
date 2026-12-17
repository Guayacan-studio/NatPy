# natpy-test: kind=error expect=error
# summary: a bare plain `Enum` nested in a container annotation is rejected -- only a whole parameter annotation desugars
# expect-error: a container element type needs a concrete enum class
from __future__ import annotations
from enum import Enum, auto


class Mode(Enum):
    M0 = auto()


def labels(vs: list[Enum]) -> int:
    return len(vs)


def __main__() -> int:
    return 0
