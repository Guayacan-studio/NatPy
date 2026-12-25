# natpy-test: kind=error expect=error
# summary: 'super().__init__(...)' passes nothing where it reaches object's, below a base without a constructor too
# expect-error: 'object.__init__()' takes no arguments -- class 'S0' has no base class to forward them to
# expect-error: 'object.__init__()' takes no arguments -- class 'S1' has no base class to forward them to
# expect-error: 'object.__init__()' takes no arguments -- class 'S2' has no base class to forward them to
# expect-error: 'object.__init__()' takes no arguments -- class 'S3' has no base class to forward them to
# expect-error: 'object.__init__()' takes no arguments -- class 'S4' has no base class to forward them to
from __future__ import annotations

from abc import ABC
from dataclasses import dataclass


class Plain:
    pass


def plain() -> Plain:
    return Plain()


@dataclass
class Data:
    x: int


class Built(Data):
    def __init__(self) -> None:
        super().__init__(1)


class Again:
    def __init__(self) -> None:
        plain().__init__(1)
        self.__init__(1)


class Raised(ValueError):
    def __init__(self) -> None:
        super().__init__("no")


class Twice(Built):
    def __init__(self) -> None:
        super().__init__()


class S0:
    def __init__(self) -> None:
        super().__init__(k=1)


class S1(object):
    def __init__(self) -> None:
        super().__init__(1)


class S2(ABC):
    def __init__(self) -> None:
        super().__init__(1)


class S3(ABC):
    def __init__(self) -> None:
        if True:
            super().__init__(*[1])


class S4(Plain):
    def __init__(self) -> None:
        if True:
            super().__init__(1)


def __main__() -> int:
    return 0
