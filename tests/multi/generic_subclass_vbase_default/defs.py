from __future__ import annotations
from typing import Iterable


class Root[T]:
    items: list[T]

    def __init__(self, items: Iterable[T] | None = None) -> None:
        self.items = list(items) if items is not None else []

    def append(self, item: T) -> None:
        self.items.append(item)

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, i: int) -> T:
        return self.items[i]


# A generic class over a generic, all-virtually-inherited base (classes-inheritance.md) whose own
# `__init__` forwards straight through to the base's, defaulted parameter included.
class Base[T](Root[T]):
    def __init__(self, items: Iterable[T] | None = None) -> None:
        super().__init__(items)
