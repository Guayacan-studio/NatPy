# natpy-test: kind=error expect=error
# summary: a call through a class of a name it has no static or class method for is a check error, for user and builtin
#   classes, generic ones included
# exercises: 01-type-system/classes-inheritance.md §7
# expect-error: type object 'A' has no attribute 'nosuch'
# expect-error: 'A.size' is an instance attribute
# expect-error: type object 'str' has no attribute 'nosuch'
# expect-error: type object 'int' has no attribute 'nosuch'
# expect-error: type object 'list' has no attribute 'nosuch'
# expect-error: type object 'list[int]' has no attribute 'nosuch'
# expect-error: 'twice' cannot be called through a class value: call it on the instance, or write 'A.twice(...)'
# expect-error: class variable 'A.hook' cannot be called through the class
# expect-error: 'A.limit' is a class variable of type 'int', not a method: write it without the '()'
from __future__ import annotations

from typing import Callable, ClassVar


def inc(x: int) -> int:
    return x + 1


class A:
    size: int = 0
    limit: ClassVar[int] = 3
    hook: ClassVar[Callable[[int], int]] = inc

    @staticmethod
    def twice(x: int) -> int:
        return x * 2

    def through_type(self) -> int:
        return type(self).twice(2)


def __main__() -> int:
    A.nosuch(1)
    A.size()
    A.hook(1)
    A.limit()
    str.nosuch("a")
    int.nosuch(1)
    list.nosuch([1])
    list[int].nosuch([1])
    return 0
