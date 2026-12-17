# natpy-test: kind=error expect=error error-stage=check
# summary: a field whose empty state is a null sentinel, read before __init__ assigns it -- directly, through a method __init__ calls, or through a property getter -- is rejected; a helper that assigns before reading is not
# expect-error: field '_items' of class 'Registry' is read before '__init__' assigns it: '_make' reads it
# expect-error: '_items' is read here
# expect-error: field 'a' of class 'Direct' is read before '__init__' assigns it
# expect-error: field 'data' of class 'ViaProperty' is read before '__init__' assigns it: 'size' reads it
from __future__ import annotations


class Registry:
    _items: list[int]
    first: int

    def __init__(self) -> None:
        self.first = self._make()
        self._items = [self.first]

    def _make(self) -> int:
        self._items.append(1)
        return 1


class Direct:
    a: list[int]
    b: int

    def __init__(self) -> None:
        self.b = len(self.a)
        self.a = [2]


class ViaProperty:
    data: list[int]

    def __init__(self) -> None:
        print(self.size)
        self.data = []

    @property
    def size(self) -> int:
        return len(self.data)


# Not errors: a method that assigns a field before reading it, and reads after the assignment.
class Fine:
    items: list[int]
    count: int

    def __init__(self) -> None:
        self._reset()
        self.items = [1]
        self.count = self._size()
        self.items += [self.count]

    def _reset(self) -> None:
        self.items = []
        self.items.append(0)

    def _size(self) -> int:
        return len(self.items)


def __main__() -> int:
    return 0
