# natpy-test: kind=error expect=error error-stage=check
# summary: a Protocol bound is satisfied structurally -- a type argument without the protocol's members is rejected at the instantiation site, not deep inside a C++ template
# expect-error: does not satisfy the bound 'Sortable' of type parameter 'T' of 'Bag': it has no '__lt__'
from __future__ import annotations
from abc import abstractmethod
from typing import Protocol


class Sortable(Protocol):
    @abstractmethod
    def __lt__(self, other: object) -> bool: ...


class Plain:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


class Bag[T: Sortable]:
    items: list[T]

    def __init__(self, items: list[T]) -> None:
        self.items = items


def make() -> Bag[Plain]:
    return Bag[Plain]([Plain(1)])
