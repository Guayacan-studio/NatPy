# natpy-test: kind=error expect=error error-stage=check
# summary: `a += b` on a class without the in-place dunder a subclass declares is rejected, as is a reflected dunder that
#   Python would ask before a base's forward one and that returns something else (classes-inheritance.md §5e)
# expect-error: '+=' on a 'Base': a subclass declares '__iadd__', which Python would run for an instance of it
# expect-error: 'Sub.__rsub__' returns 'int' where 'Base.__sub__' returns 'str': Python asks it first when the left operand is a 'Base'
from __future__ import annotations


class Base:
    def __add__(self, o: Base) -> Base:
        return self

    def __sub__(self, o: Base) -> str:
        return "sub"


class Sub(Base):
    def __iadd__(self, o: Base) -> Base:
        return o

    def __rsub__(self, o: Base) -> int:
        return 1


def __main__() -> int:
    a: Base = Sub()
    a += Base()
    print(Base() - a)
    return 0
