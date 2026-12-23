# natpy-test: kind=error expect=error error-stage=check
# summary: isinstance against a Protocol that a class satisfies by name alone -- another signature, a property, an
#   attribute, a builtin class -- would answer False where CPython answers True
# expect-error: isinstance() against 'Sized2' would be False for 'bytearray', 'bytes', 'dict'
# expect-error: isinstance() against 'Named' would be False for 'A', which has its members but does not derive from it: write 'class A(Named)'
# expect-error: isinstance() against 'Sizer' would be False for 'A'
# expect-error: isinstance() against 'HasArea' would be False for 'A'
from __future__ import annotations

from typing import Protocol, runtime_checkable
from dataclasses import dataclass


class Plain(Protocol):
    def draw(self) -> str: ...


@runtime_checkable
class Sized2(Protocol):
    def __len__(self) -> int: ...


@runtime_checkable
class Named(Protocol):
    name: str


@runtime_checkable
class Sizer(Protocol):
    def size(self, n: int) -> int: ...


@runtime_checkable
class HasArea(Protocol):
    @property
    def area(self) -> int: ...


class A:
    name: str = "a"

    @property
    def area(self) -> int:
        return 1

    def size(self) -> int:
        return 1


class B(HasArea):
    @property
    def area(self) -> int:
        return 1


def __main__() -> int:
    a: object = A()
    print(isinstance(a, Sized2), isinstance(a, Named), isinstance(a, Sizer), isinstance(a, HasArea))
    b: B = B()
    print(isinstance(b, HasArea))
    return 0
