# natpy-test: kind=case expect=run
# summary: a subclass of a generic list-holding base initialises a generic-class field from another generic class's
#   ctor in __init__ and extends an inherited method through super()
# exercises: generics.md, classes.md

from __future__ import annotations
from typing import Callable
from typing import Iterable
from test_registry import ITestRegistry


class SubOfList__Event[T]:
    _subs: list[Callable[[T], None]]

    def __init__(self) -> None:
        self._subs = []

    def fire(self, data: T) -> None:
        for sub in self._subs:
            sub(data)

    def subscribe(self, cb: Callable[[T], None]) -> None:
        self._subs.append(cb)


class SubOfList__Base[T]:
    _items: list[T]

    def __init__(self, items: Iterable[T] | None = None) -> None:
        self._items = list(items) if items is not None else []

    def append(self, item: T) -> None:
        self._items.append(item)

    def items(self) -> list[T]:
        return self._items


class SubOfList__Obs[T](SubOfList__Base[T]):
    __on_changed: SubOfList__Event[list[T]]

    def __init__(self, items: Iterable[T] | None = None) -> None:
        super().__init__(items)
        self.__on_changed = SubOfList__Event[list[T]]()

    @property
    def on_changed(self) -> SubOfList__Event[list[T]]:
        return self.__on_changed

    def append(self, item: T) -> None:
        super().append(item)
        self.on_changed.fire([item])


def test_generic_subclass_of_list_field_from_generic_ctor() -> None:
    seen: list[int] = []
    obs = SubOfList__Obs[int]([1, 2])
    obs.on_changed.subscribe(lambda d: seen.extend(d))
    obs.append(3)
    assert seen == [3]
    assert obs.items() == [1, 2, 3]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generic_subclass_of_list_field_from_generic_ctor,
                             test_generic_subclass_of_list_field_from_generic_ctor.__name__)
