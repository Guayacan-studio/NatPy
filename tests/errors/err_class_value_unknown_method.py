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
from __future__ import annotations


class A:
    size: int = 0


def __main__() -> int:
    A.nosuch(1)
    A.size()
    str.nosuch("a")
    int.nosuch(1)
    list.nosuch([1])
    list[int].nosuch([1])
    return 0
