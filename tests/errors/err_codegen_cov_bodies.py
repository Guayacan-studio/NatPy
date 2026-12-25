# natpy-test: kind=error expect=error error-stage=check
# summary: bodies that cannot give what is asked of them: `super()` into an abstract method that is only declared, and an
#   abstract or a protocol method that does something but can end without returning its value
# expect-error: 'super().f()' reaches an abstract method with no body to run
# expect-error: 'super().p' reaches an abstract method with no body to run
from __future__ import annotations

from abc import ABC, abstractmethod


class A(ABC):
    @abstractmethod
    def f(self) -> int: ...

    @property
    @abstractmethod
    def p(self) -> int:
        """Only declared."""


class B(A):
    def f(self) -> int:
        return super().f()

    @property
    def p(self) -> int:
        return super().p


def __main__() -> int:
    return B().f()
