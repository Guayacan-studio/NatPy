from __future__ import annotations


class Base:
    _items: list[int]

    def __init__(
        self,
        a: int = 0,
        b: int = 0,
        c: int = 0,
        d: int = 0,
        e: int = 0,
        f: int = 0,
        items: list[int] | None = None,
    ) -> None:
        self._items = []
        if items is not None:
            self._items.extend(items)

    @property
    def items(self) -> list[int]:
        return self._items
