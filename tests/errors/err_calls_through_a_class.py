# natpy-test: kind=error expect=error
# summary: what a class name or a class value can and cannot call
# expect-error: 'Abstract.f' is abstract: calling it through the class runs no implementation
# expect-error: 'Record.__init__(self, ...)' on a dataclass base is not supported -- write 'super().__init__(...)'
# expect-error: 'Generic1.f(obj, ...)' through a generic class is not supported -- call the method on the instance, or through 'super()'
# expect-error: 'Generic1.g' depends on the type parameters of 'Generic1': name them in the call ('Generic1[...].g(...)')
# expect-error: a method cannot be called through a 'type[T]' value: its class is a type parameter -- call 'make' on an instance, or pass it as a Callable
# expect-error: 'Base' declares no '__eq__' to call through the class: use the operator or builtin it implements on the instance ('==', 'hash()', 'repr()', 'str()', ...)
# expect-error: '__del__' is not callable on a @value_type: it lowers directly into the struct's destructor and has no separate, user-invocable method form
# expect-error: the static property-descriptor form ('Point.twice') is not supported on a @value_type; read the property on an instance instead ('v.twice')
# expect-error: '__name__' is not supported on this expression -- only a class/type value (a bare class name, type(x), x.__class__) or a directly-named function has '__name__'; an instance does not (matching CPython's AttributeError there)
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from natpy import value_type


class Generic1[T]:
    def f(self, x: T) -> T:
        return x

    @staticmethod
    def g(x: T) -> T:
        return x


class Abstract(ABC):
    @abstractmethod
    def f(self) -> int: ...


class Concrete(Abstract):
    def f(self) -> int:
        return Abstract.f(self)


class Base:
    x: int

    def __init__(self) -> None:
        self.x = 1

    @staticmethod
    def make() -> int:
        return 1


@dataclass
class Record(Base):
    y: int


class Derived(Record):
    def __init__(self) -> None:
        Record.__init__(self, 1)


@value_type
class Point:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def __del__(self) -> None:
        pass

    @property
    def twice(self) -> int:
        return self.x * 2


def use[T: Base](g: Generic1[int], t: type[T], c: type[Base], p: Point) -> None:
    Generic1.f(g, 1)
    Generic1.g(1)
    t.make()
    c.__eq__(1)
    Point.__del__(p)
    print(Point.twice)
    print(p.__name__)


def __main__() -> int:
    return 0
