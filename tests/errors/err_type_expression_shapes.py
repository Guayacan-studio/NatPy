# natpy-test: kind=error expect=error
# summary: annotations that name no type
# expect-error: generic method 'Shape.paint' cannot be abstract: its type parameter '__E0' is neither unbounded nor bounded by a plain class
# expect-error: an unpacked type parameter ('*Ts', PEP 646 TypeVarTuple) is not supported: NatPy collects '*args: T' into one list[T]; type heterogeneous arguments as 'object' and narrow each with isinstance()
# expect-error: bare 'Final' requires an explicit type argument here -- use 'Final[T]'
# expect-error: a union needs at least one non-None member
# expect-error: a bare 'Enum' is only allowed as a whole parameter annotation, where it desugars to an implicit enum-kind-bounded type parameter
# expect-error: unsupported type expression shape
# expect-error: unresolved module reference 'nowhere' in type expression
# expect-error: unresolved type name 'Loop'
# expect-error: type alias 'Loop' is defined in terms of itself
# expect-error: parameter 'color' of abstract method 'Shape.paint' cannot be annotated 'Enum': the annotation lowers to a C++ member template, which cannot be pure virtual -- annotate a concrete enum class instead
from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum
from typing import Final, Union


type Loop = Back
type Back = Loop


called: list().Item = 1
unknown: nowhere.Item = 1


def starred[*Ts](*args: *Ts) -> int:
    return 1


def bare_final(x: Final) -> int:
    return 1


def no_member(x: Union[None]) -> int:
    return 1


def enum_values(**kw: Enum) -> int:
    return 1


class Shape(ABC):
    @abstractmethod
    def paint(self, color: Enum) -> int: ...


def __main__() -> int:
    return 0
