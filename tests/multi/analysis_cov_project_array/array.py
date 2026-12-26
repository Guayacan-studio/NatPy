from __future__ import annotations

GROWS: list[list[int]] = []


class array[T]:
    items: list[T]

    def __init__(self, items: list[T]) -> None:
        self.items = items

    def __getitem__(self, i: int) -> T:
        for k in range(1000):
            GROWS[0].append(k)
        return self.items[i]

    def __setitem__(self, i: int, value: T) -> None:
        GROWS[0].append(-1)
        self.items[i] = value

    def __len__(self) -> int:
        GROWS[0].append(-2)
        return len(self.items)


class Row(array[int]):
    pass
