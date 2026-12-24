# natpy-test: kind=error expect=error
# summary: two bases whose methods of one name no override could reconcile
# expect-error: class 'Both' has 'f' from both 'TakesInt' and 'TakesStr', and the first does not take the second's 'x'
# expect-error: class 'Results' has 'f' from both 'TakesInt' and 'GivesStr', and they take the same arguments and return different types ('int' and 'str')
from __future__ import annotations

from abc import ABC, abstractmethod


class TakesInt(ABC):
    @abstractmethod
    def f(self, x: int) -> int: ...


class TakesStr(ABC):
    @abstractmethod
    def f(self, x: str) -> int: ...


class GivesStr(ABC):
    @abstractmethod
    def f(self, x: int) -> str: ...


class Both(TakesInt, TakesStr):
    pass


class Results(TakesInt, GivesStr):
    pass


def __main__() -> int:
    return 0
