from __future__ import annotations


class Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value


class Pair[K, V]:
    key: K
    val: V

    def __init__(self, key: K, val: V) -> None:
        self.key = key
        self.val = val
