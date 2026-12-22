# natpy-test: kind=error expect=error
# summary: a class decorator the compiler does not know is rejected, whether it is a function of this module, an
#   undefined name, a stdlib decorator or a user function spelled like a compiler one, never silently ignored
# exercises: 01-type-system/classes-inheritance.md §5
# expect-error: class decorator '@register' on 'A' is not supported
# expect-error: class decorator '@functools.total_ordering' on 'B' is not supported
# expect-error: class decorator '@missing.deco' on 'C' is not supported
# expect-error: decorator '@final' refers to
from __future__ import annotations
import functools


def register(cls: object) -> object:
    return cls


def final(cls: object) -> object:
    return cls


@register
class A:
    pass


@functools.total_ordering
class B:
    pass


@missing.deco
class C:
    pass


@final
class D:
    pass


def __main__() -> int:
    return 0
