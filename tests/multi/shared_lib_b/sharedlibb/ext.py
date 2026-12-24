# Library B of test_library_bundle_shared_e2e.py: built against library A's shared bundle, it subclasses A's class,
# re-raises A's exception, reads A's module variable and builds cycles of A's objects.
from __future__ import annotations

from sharedliba.core import Base, LibError, Node, counter, fail


class Derived(Base):
    def name(self) -> str:
        return "derived"

    @staticmethod
    def kind() -> str:
        return "redefined"


def make_derived() -> Base:
    return Derived()


def reraise() -> None:
    try:
        fail("from a")
    except LibError as e:
        raise LibError("b saw " + str(e))


def read_counter() -> int:
    return counter[0]


def make_cycles(count: int) -> None:
    for _ in range(count):
        first = Node("cycle")
        second = Node("cycle")
        first.other = second
        second.other = first
