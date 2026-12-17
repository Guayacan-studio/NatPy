# natpy-test: kind=case expect=run
# summary: a bare empty literal / list() argument to a generic class ctor keeps the enclosing class's own type parameter
# exercises: generics.md, collections.md

from __future__ import annotations
from dataclasses import dataclass
from test_registry import ITestRegistry


@dataclass(frozen=True)
class GenericCtorEmpty__Change[T]:
    added: list[T]
    removed: list[T]


class GenericCtorEmpty__Holder[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def add(self, item: T) -> GenericCtorEmpty__Change[T]:
        self.items.append(item)
        return GenericCtorEmpty__Change[T]([item], [])

    def drop(self, item: T) -> GenericCtorEmpty__Change[T]:
        self.items.remove(item)
        return GenericCtorEmpty__Change[T]([], [item])

    def nothing(self) -> GenericCtorEmpty__Change[T]:
        return GenericCtorEmpty__Change[T]([], list())


def test_generic_ctor_empty_literal_enclosing_type_param() -> None:
    holder = GenericCtorEmpty__Holder[int]()
    added = holder.add(5)
    assert added.added == [5]
    assert len(added.removed) == 0
    dropped = holder.drop(5)
    assert len(dropped.added) == 0
    assert dropped.removed == [5]
    nothing = holder.nothing()
    assert len(nothing.added) == 0
    assert len(nothing.removed) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generic_ctor_empty_literal_enclosing_type_param,
                             test_generic_ctor_empty_literal_enclosing_type_param.__name__)
