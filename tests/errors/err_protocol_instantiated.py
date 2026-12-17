# natpy-test: kind=error expect=error error-stage=check
# summary: a Protocol describes what a bound requires; it is not a class and cannot be constructed
# expect-error: is a Protocol -- a structural contract, not a class
from __future__ import annotations
from abc import abstractmethod
from typing import Protocol


class Sortable(Protocol):
    @abstractmethod
    def __lt__(self, other: object) -> bool: ...


def make() -> object:
    return Sortable()
