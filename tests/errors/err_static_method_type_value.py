# natpy-test: kind=error expect=error error-stage=check
# summary: a static or class method that a subclass redefines cannot be called through a `type[C]` value, which may hold
#   that subclass; an overloaded one not through an instance either (classes-inheritance.md §5e)
# expect-error: 'Base.kind' cannot be called through a 'type[Base]' value: the class it holds may redefine 'kind'
# expect-error: 'Base.pick' cannot be called through an instance: a subclass redefines it
from __future__ import annotations


class Base:
    @staticmethod
    def kind() -> str:
        return "base"

    @staticmethod
    def pick[T](x: T) -> T:
        return x


class Sub(Base):
    @staticmethod
    def kind() -> str:
        return "sub"

    @staticmethod
    def pick[T](x: T) -> T:
        raise ValueError("no")


def ask(t: type[Base]) -> str:
    return t.kind()


def __main__() -> int:
    b: Base = Sub()
    print(ask(Sub), b.pick(3))
    return 0
