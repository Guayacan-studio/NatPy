# natpy-test: kind=error expect=error
# summary: an overloaded method may only override one whose overload set is
#          the identical ordered signature list -- a non-identical override
#          (here Derived drops the `str` overload) would let C++ name hiding
#          silently drop the base overload it doesn't redeclare
#          (functions-and-calls.md §11)
# expect-error: an overloaded method may only override one whose overload set is identical, signature for signature
from __future__ import annotations

from typing import overload


class Base:
    @overload
    def get(self, key: int) -> int: ...
    @overload
    def get(self, key: str) -> int: ...
    def get(self, key: int | str) -> int:
        return 1


class Derived(Base):
    def get(self, key: int) -> int:
        return 2


def __main__() -> int:
    print(Derived().get(1))
    return 0
