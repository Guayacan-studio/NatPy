# natpy-test: kind=case expect=run
# summary: an override may narrow its return class (`-> Sub` over `-> Base`); a call through the base keeps virtual
#   dispatch, a call through the subclass sees the narrow type, and a chain of narrowings stays consistent
# exercises: 01-type-system/classes-inheritance.md
from __future__ import annotations
from test_registry import ITestRegistry


class Animal:
    def name(self) -> str:
        return "animal"


class Dog(Animal):
    def name(self) -> str:
        return "dog"

    def bark(self) -> str:
        return "woof"


class Puppy(Dog):
    def name(self) -> str:
        return "puppy"

    def squeak(self) -> str:
        return "squeak"


class Shelter:
    def adopt(self, tag: int, label: str = "x") -> Animal:
        return Animal()

    def count(self) -> int:
        return 0


class DogShelter(Shelter):
    def adopt(self, tag: int, label: str = "x") -> Dog:
        return Dog()


class PuppyShelter(DogShelter):
    def adopt(self, tag: int, label: str = "x") -> Puppy:
        return Puppy()


class PlainDogShelter(DogShelter):
    def adopt(self, tag: int, label: str = "x") -> Dog:
        return super().adopt(tag, label)


class Maker:
    def make(self) -> Animal:
        raise NotImplementedError()


class DogMaker(Maker):
    def make(self) -> Dog:
        return Dog()

    def twice(self) -> str:
        return self.make().bark() + self.make().bark()


class IPen:
    def pick(self) -> Animal | None:
        raise NotImplementedError()


class DogPen(IPen):
    waiting: Dog | None

    def __init__(self) -> None:
        self.waiting = Dog()

    def pick(self) -> Dog | None:
        taken = self.waiting
        self.waiting = None
        return taken


def adopt_via_base(s: Shelter) -> str:
    return s.adopt(1).name()


def test_static_type_is_narrow() -> None:
    d = DogShelter()
    assert d.adopt(1).bark() == "woof"
    p = PuppyShelter()
    assert p.adopt(1).squeak() == "squeak"
    assert p.adopt(2, "y").bark() == "woof"
    assert DogMaker().make().bark() == "woof"
    assert DogMaker().twice() == "woofwoof"


def test_virtual_dispatch_through_base() -> None:
    assert adopt_via_base(Shelter()) == "animal"
    assert adopt_via_base(DogShelter()) == "dog"
    assert adopt_via_base(PuppyShelter()) == "puppy"
    assert adopt_via_base(PlainDogShelter()) == "dog"
    m: Maker = DogMaker()
    assert m.make().name() == "dog"
    dm: DogShelter = PuppyShelter()
    assert dm.adopt(3).bark() == "woof"
    assert dm.adopt(3).name() == "puppy"


def test_nullable_narrowing() -> None:
    pen = DogPen()
    first = pen.pick()
    assert first is not None
    assert first.bark() == "woof"
    assert pen.pick() is None
    base: IPen = DogPen()
    got = base.pick()
    assert got is not None
    assert got.name() == "dog"


def test_super_call_and_bound_method() -> None:
    assert PlainDogShelter().adopt(1).bark() == "woof"
    f = DogMaker().make
    assert f().bark() == "woof"
    g = PuppyShelter().adopt
    assert g(1, "z").squeak() == "squeak"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_static_type_is_narrow, test_static_type_is_narrow.__name__)
    registry.add_test_method(test_virtual_dispatch_through_base, test_virtual_dispatch_through_base.__name__)
    registry.add_test_method(test_nullable_narrowing, test_nullable_narrowing.__name__)
    registry.add_test_method(test_super_call_and_bound_method, test_super_call_and_bound_method.__name__)
