# natpy-test: kind=error expect=error
# summary: a class takes from its first base what callers of the second one can use, in an order CPython accepts
# expect-error: class 'Both' has 'number' from both 'First' and 'Second', and they take the same arguments and return different types
# expect-error: class 'Both' has 'values' from both 'First' and 'Second', and only one of them is a generator (classes-inheritance.md §1b)
# expect-error: class 'Both' has 'nothing' from both 'First' and 'Second', and they take the same arguments and return different types
# expect-error: class 'Both' has 'one' from both 'First' and 'Second', and only one returns a value (classes-inheritance.md §1b)
# expect-error: class 'Both' has 'wide' from both 'First' and 'Second', and the first does not return what the second does (classes-inheritance.md §1b)
# expect-error: class 'Redefined' has 'values' from both 'First' and 'Second', and only one of them is a generator (classes-inheritance.md §1b)
# expect-error: class 'Redefined' has 'one' from both 'First' and 'Second', and only one returns a value (classes-inheritance.md §1b)
# expect-error: class 'Redefined' has 'wide' from both 'First' and 'Second', and the first does not return what the second does (classes-inheritance.md §1b)
# expect-error: class 'Redefined' has 'number' from both 'First' and 'Second', and they take the same arguments and return different types
# expect-error: class 'Redefined' has 'nothing' from both 'First' and 'Second', and they take the same arguments and return different types
# expect-error: class 'OverloadedFirst' has 'f' from both 'Overloaded' and 'Plain', and a call through 'Plain' could not reach the first, since one is generic or overloaded
# expect-error: class 'OverloadedSecond' has 'f' from both 'Plain' and 'Overloaded', and a call through 'Overloaded' could not reach the first, since one is generic or overloaded
# expect-error: class 'TemplatedFirst' has 'f' from both 'Templated' and 'Plain', and a call through 'Plain' could not reach the first, since one is generic or overloaded
# expect-error: class 'TemplatedSecond' has 'f' from both 'Plain' and 'Templated', and a call through 'Templated' could not reach the first, since one is generic or overloaded
# expect-error: class 'FieldAndProperty' has the attribute 'x' from both 'Field' and 'Property': a read through a 'Property' would not see the first one's
# expect-error: class 'PropertyAndField' has the attribute 'x' from both 'Property' and 'Field': a read through a 'Field' would not see the first one's
# expect-error: class 'SharedTwice' has the attribute 'k' from both 'Shared1' and 'Shared2': a read through a 'Shared2' would not see the first one's
# expect-error: the bases of class 'BadOrder' have no consistent method resolution order (CPython raises TypeError): name a class before the classes it derives from
# expect-error: class 'Cycle' inherits from itself (directly or through its bases)
# expect-error: class 'CycleBack' inherits from itself (directly or through its bases)
# expect-error: class 'Diamond' has 'f' from both 'Cooperative' and 'Plain', and the first takes no parameter for 'a' (classes-inheritance.md §1b)
# expect-error: class 'Diamond' puts 'Plain' after 'Cooperative' in its method resolution order, so CPython's 'super().f' in 'Cooperative' would reach it for a 'Diamond' instance; NatPy resolves super() statically from 'Cooperative' alone and reaches 'object'
# expect-error: class 'InitDiamond' puts 'PlainInit' after 'WithInit' in its method resolution order, so CPython's 'super().__init__' in 'WithInit' would reach it for a 'InitDiamond' instance; NatPy resolves super() statically from 'WithInit' alone and reaches 'object'
# expect-error: the bases of class 'BadLast' have no consistent method resolution order (CPython raises TypeError): name a class before the classes it derives from
from __future__ import annotations

from abc import ABC
from collections.abc import Iterator
from dataclasses import dataclass
from typing import ClassVar, overload


class First(ABC):
    def number(self) -> int:
        return 1

    def values(self) -> Iterator[int]:
        yield 1

    def nothing(self) -> None:
        pass

    def one(self, x: int = 1) -> int:
        return x

    def wide(self, x: int = 1) -> object:
        return x


class Second(ABC):
    def number(self) -> None:
        pass

    def values(self) -> Iterator[int]:
        return iter([1])

    def nothing(self) -> int:
        return 1

    def one(self) -> None:
        pass

    def wide(self) -> int:
        return 1


class Both(First, Second):
    pass


class Redefined(First, Second):
    def number(self) -> int:
        return 2

    def nothing(self) -> None:
        pass


class Overloaded(ABC):
    @overload
    def f(self, a: int) -> int: ...
    @overload
    def f(self, a: str) -> int: ...
    def f(self, a: int | str) -> int:
        return 1


class Plain(ABC):
    def f(self, a: int) -> int:
        return 2


class Templated(ABC):
    def f[T](self, a: T) -> int:
        return 3


class OverloadedFirst(Overloaded, Plain):
    pass


class OverloadedSecond(Plain, Overloaded):
    pass


class TemplatedFirst(Templated, Plain):
    pass


class TemplatedSecond(Plain, Templated):
    pass


class Field:
    x: int = 1


class SubField(Field):
    pass


class Property(ABC):
    @property
    def x(self) -> int:
        return 3


class FieldAndProperty(SubField, Property):
    pass


class PropertyAndField(Property, SubField):
    pass


class Shared1:
    k: ClassVar[int] = 1


class Shared2:
    k: ClassVar[int] = 2


class SharedTwice(Shared1, Shared2):
    pass


class SharedOwn(Shared1, Shared2):
    k: ClassVar[int] = 3


class Base:
    pass


class Derived(Base):
    pass


class BadOrder(Base, Derived):
    pass


class BelowBadOrder(BadOrder):
    pass


class Cycle(CycleBack, Base):
    pass


class CycleBack(Cycle):
    pass


class Cooperative(ABC):
    def f(self) -> int:
        return super().f()


class Diamond(Cooperative, Plain):
    pass


class WithInit(ABC):
    def __init__(self) -> None:
        super().__init__()


class PlainInit:
    n: int

    def __init__(self) -> None:
        self.n = 1


class InitDiamond(WithInit, PlainInit):
    pass


class BadLater(BadLast):
    pass


class BadLast(Base, Derived):
    pass


@dataclass(init=False)
class NoInit:
    n: int = 1


class NoInitDiamond(WithInit, NoInit):
    pass


def __main__() -> int:
    return 0
