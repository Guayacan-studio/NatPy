# natpy-test: kind=case expect=run
# summary: a `property` object read off a class (`Cls.prop`-shaped, not an instance) and stored
#   in a `property`-typed field, later dispatched generically via `.__get__`/`.__set__` against a
#   base-typed (not the concrete owning class) receiver -- the shape a real game's `PropertyRef`
#   needs (property_ref.py). Exercises the real `Property[I, V]` descriptor object reached through
#   the abstract `property` interface, and the explicit `assert x is not None` narrow required
#   before returning its `-> object | None` `__get__` result as a non-nullable `object`.
# exercises: 01-type-system/classes-inheritance.md §7 (properties)

from __future__ import annotations
from dataclasses import dataclass
from typing import cast, final

from test_registry import ITestRegistry


class Base:
    def marker(self) -> str:
        return "base"


@final
class Counter(Base):
    _n: int

    def __init__(self, n: int) -> None:
        self._n = n

    @property
    def count(self) -> int:
        return self._n

    @count.setter
    def count(self, value: int) -> None:
        self._n = value


@final
@dataclass(frozen=True)
class ValueRef:
    target: Base
    name: property

    def apply(self, value: object) -> None:
        self.name.__set__(self.target, value)

    def get(self) -> object:
        value = self.name.__get__(self.target)
        assert value is not None
        return value


def test_get_and_apply_round_trip() -> None:
    counter = Counter(5)
    ref = ValueRef(counter, Counter.count)

    got = ref.get()
    assert isinstance(got, int)
    assert cast(int, got) == 5

    ref.apply(41)
    assert counter.count == 41

    got2 = ref.get()
    assert isinstance(got2, int)
    assert cast(int, got2) == 41


def test_get_through_base_typed_target() -> None:
    # `target` is stored typed `Base`, not the concrete `Counter` -- the receiver is genuinely
    # type-erased at the storage site, same as a real game's `PropertyRef.target: IGameNode`.
    counter = Counter(9)
    base_target: Base = counter
    ref = ValueRef(base_target, Counter.count)
    value = ref.get()
    assert isinstance(value, int)
    assert cast(int, value) == 9


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_get_and_apply_round_trip, test_get_and_apply_round_trip.__name__)
    registry.add_test_method(test_get_through_base_typed_target, test_get_through_base_typed_target.__name__)
