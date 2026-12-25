# natpy-test: kind=error expect=error
# summary: an override takes every call its base's method takes
# expect-error: 'Derived.optional' overrides 'Base.optional' and requires 'a', which a call may omit there: a call through 'Base' could not reach it
# expect-error: 'Derived.keyword' overrides 'Base.keyword' and takes no parameter named 'b': a call through 'Base' could not reach it
# expect-error: 'Derived.spread' overrides 'Base.spread' and takes no '**rest': a call through 'Base' could not reach it
# expect-error: 'Derived.two' overrides 'Base.two' and takes no parameter for 'a': a call through 'Base' could not reach it
# expect-error: 'Derived.named' overrides 'Base.named' and takes no parameter named 'c': a call through 'Base' could not reach it
# expect-error: 'Derived.one' overrides 'Base.one' and takes no parameter named 'c': a call through 'Base' could not reach it
from __future__ import annotations

class Base:
    def optional(self, a: int = 1) -> int:
        return a

    def keyword(self, a: int, *, b: int) -> int:
        return a + b

    def spread(self, a: int, **rest: int) -> int:
        return a

    def two(self, a: int, b: int, *, c: int) -> int:
        return a

    def named(self, *, c: int, d: int) -> int:
        return c

    def one(self, *, c: int) -> int:
        return c


class Derived(Base):
    def optional(self, a: int) -> int:
        return a

    def keyword(self, b: int, *, c: int = 1) -> int:
        return b

    def spread(self, a: int) -> int:
        return a

    def two(self) -> int:
        return 1

    def named(self, c: int, /, d: int = 2) -> int:
        return d

    def one(self, *c: int, d: int = 1) -> int:
        return d


def __main__() -> int:
    return 0
