# Overrides judged against a base class that is itself an error. These stop a module before its bodies are checked.
from __future__ import annotations

from collections.abc import Iterable, Iterator


class Numbers(Iterable):  # ERR generic class '_Iterable' needs its type arguments here
    def __iter__(self) -> Iterator[int]:  # ERR cannot return '_Iterator[int]'
        yield 1


class Collects:
    def all(self) -> Iterable[int]:
        return [1]


class CollectsNumbers(Collects):
    def all(self) -> Numbers:  # ERR cannot return 'Numbers'
        return Numbers()


class Bare:
    def __iter__(self) -> Iterator:  # ERR generic class '_Iterator' needs its type arguments here
        yield 1


class CollectsBare(Collects):
    def all(self) -> list:  # ERR generic class 'list' needs its type arguments here
        return []


def __main__() -> int:
    return 0
