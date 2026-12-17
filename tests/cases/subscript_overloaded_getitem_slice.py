# natpy-test: kind=case expect=run
# summary: a subscript read is typed by the `__getitem__` overload its key selects -- on a user MutableSequence (or a
#   Sequence-typed value) `seq[a:b]` is the slice overload's result (a Sequence), `seq[i]` the element -- not by the
#   overload set's first member; both the checker's result type and the call it lowers to follow the key
# exercises: 03-semantics/dunder-methods.md, 01-type-system/unions.md
from __future__ import annotations
from test_registry import ITestRegistry
from typing import Iterable
from typing import Iterator
from typing import MutableSequence
from typing import Sequence
from typing import SupportsIndex
from typing import overload


class Items[T](MutableSequence[T]):
    __items: list[T]

    def __init__(self) -> None:
        self.__items = list[T]()

    def __len__(self) -> int:
        return len(self.__items)

    def __iter__(self) -> Iterator[T]:
        return iter(self.__items)

    def __reversed__(self) -> Iterator[T]:
        return reversed(self.__items)

    def __contains__(self, item: object) -> bool:
        return item in self.__items

    @overload
    def __getitem__(self, index: int) -> T: ...
    @overload
    def __getitem__(self, index: SupportsIndex) -> T: ...
    @overload
    def __getitem__(self, index: slice) -> Sequence[T]: ...
    def __getitem__(self, index: int | SupportsIndex | slice) -> T | Sequence[T]:
        if isinstance(index, slice):
            return self.__items[index]
        return self.__items[index]

    @overload
    def __setitem__(self, key: int, value: T) -> None: ...
    @overload
    def __setitem__(self, key: SupportsIndex, value: T) -> None: ...
    @overload
    def __setitem__(self, key: slice, value: Iterable[T]) -> None: ...
    def __setitem__(self, key: int | SupportsIndex | slice, value: T | Iterable[T]) -> None:
        if isinstance(key, slice):
            self.__items[key] = value
        else:
            self.__items[key] = value

    @overload
    def __delitem__(self, key: int) -> None: ...
    @overload
    def __delitem__(self, key: SupportsIndex) -> None: ...
    @overload
    def __delitem__(self, key: slice) -> None: ...
    def __delitem__(self, key: int | SupportsIndex | slice) -> None:
        del self.__items[key]

    @overload
    def insert(self, index: int, value: T) -> None: ...
    @overload
    def insert(self, index: SupportsIndex, value: T) -> None: ...
    def insert(self, index: int | SupportsIndex, value: T) -> None:
        self.__items.insert(index, value)

    def append(self, item: T) -> None:
        self.__items.append(item)

    def clear(self) -> None:
        self.__items.clear()

    def reverse(self) -> None:
        self.__items.reverse()

    def extend(self, values: Iterable[T]) -> None:
        for v in values:
            self.__items.append(v)

    @overload
    def pop(self, index: int = -1) -> T: ...
    @overload
    def pop(self, index: SupportsIndex) -> T: ...
    def pop(self, index: int | SupportsIndex = -1) -> T:
        return self.__items.pop(index)


def tail(xs: Sequence[int]) -> Sequence[int]:
    return xs[1:]


def test_slice_read_is_a_sequence() -> None:
    items = Items[int]()
    for i in range(5):
        items.append(i * 10)
    part = items[1:3]
    assert len(part) == 2
    assert part[0] == 10
    assert part[1] == 20
    assert items[4] == 40
    assert items[-1] == 40


def test_slice_read_through_sequence_parameter() -> None:
    items = Items[int]()
    items.extend([1, 2, 3])
    rest = tail(items)
    assert len(rest) == 2
    assert rest[0] == 2
    assert len(tail(Items[int]())) == 0


def test_slice_read_in_a_loop() -> None:
    items = Items[int]()
    items.extend([1, 2, 3, 4])
    total = 0
    for v in items[2:]:
        total += v
    assert total == 7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_slice_read_is_a_sequence, test_slice_read_is_a_sequence.__name__)
    registry.add_test_method(test_slice_read_through_sequence_parameter, test_slice_read_through_sequence_parameter.__name__)
    registry.add_test_method(test_slice_read_in_a_loop, test_slice_read_in_a_loop.__name__)
