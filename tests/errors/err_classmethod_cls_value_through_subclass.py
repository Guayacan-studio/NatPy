# natpy-test: kind=error expect=error error-stage=check
# summary: a classmethod that constructs `cls(...)` binds cls statically to its declaring class, so calling it through a subclass (or an instance, which may be a subclass) would build the wrong class -- rejected
# expect-error: classmethod 'Base.make' uses 'cls' as a class value
from __future__ import annotations


class Base:
    def kind(self) -> str:
        return "base"

    @classmethod
    def make(cls) -> Base:
        return cls()


class Derived(Base):
    def kind(self) -> str:
        return "derived"


def __main__() -> int:
    print(Base.make().kind())
    print(Derived.make().kind())
    return 0
