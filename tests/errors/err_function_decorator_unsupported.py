# natpy-test: kind=error expect=error
# summary: a function decorator that is neither a compiler one nor a decorator function by name is rejected wherever the
#   function stands -- module level, a method, a nested def -- and a property setter must carry the property's name
# exercises: 03-semantics/function-decorators.md §2, 01-type-system/classes-inheritance.md §7
# expect-error: decorator '@missing.deco' on 'f' is not supported
# expect-error: decorator on 'g' is not supported
# expect-error: decorator '@functools.cache' on the nested function 'inner' is not supported
# expect-error: the setter of property 'size' must be named 'size' too
from __future__ import annotations
import functools


@missing.deco
def f(x: int) -> int:
    return x


@(lambda fn: fn)
def g(x: int) -> int:
    return x


class Box:
    _size: int = 0

    @property
    def size(self) -> int:
        return self._size

    @size.setter
    def resize(self, value: int) -> None:
        self._size = value


def __main__() -> int:
    @functools.cache
    def inner(x: int) -> int:
        return x

    return inner(0)
