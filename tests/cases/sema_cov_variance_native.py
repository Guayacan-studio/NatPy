# natpy-test: kind=native-only expect=run
# summary: isinstance and cast against another instantiation of the operand's generic class, and what two unrelated instantiations have in common (CPython's isinstance takes no subscripted generic, and a class cannot name itself among its bases there)
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import IntEnum
from typing import Callable, cast

from natpy import value_type


class Animal:
    n: int = 1


class Cat(Animal):
    pass


class Dog(Animal):
    pass


class Phantom[T](ABC):
    @abstractmethod
    def size(self) -> int: ...


class Three[T](Phantom[T]):
    def size(self) -> int:
        return 3


class Source[T](ABC):
    @abstractmethod
    def get(self) -> T: ...


class CatSource(Source[Cat]):
    def get(self) -> Cat:
        return Cat()


class Level(IntEnum):
    LOW = 1


class LevelSource(Source[Level]):
    def get(self) -> Level:
        return Level.LOW


@value_type
@dataclass
class Tag[T]:
    def size(self) -> int:
        return 2


def phantoms(a: Phantom[Animal], b: Phantom[Animal] | None) -> int:
    n = 0
    if isinstance(a, Phantom[Cat]):
        n += a.size()
    if isinstance(b, Phantom[Cat]):
        n += b.size() * 10
    return n


def levels(s: Source[Level]) -> int:
    return s.get() + 1 if isinstance(s, Source[int]) else 0


def tags(s: Tag[Animal]) -> int:
    return s.size() if isinstance(s, Tag[Cat]) else 0


def test_isinstance_of_another_instantiation() -> None:
    cats: Phantom[Cat] = Three[Cat]()
    assert phantoms(cats, cats) == 33
    assert phantoms(cats, None) == 3
    assert levels(LevelSource()) == 2
    assert tags(Tag[Animal]()) == 0


def widened(cats: Source[Cat], animal: Animal | None) -> str:
    source = cast(Source[Animal], cats)
    same = cast(Source[Cat], cats)
    either = cast(Animal | None, animal)
    maybe_cat = cast(Cat | None, animal)
    return f"{source.get().n} {same is cats} {either is animal} {maybe_cat is animal} {isinstance(cats, CatSource)}"


def test_casts_between_instantiations() -> None:
    assert widened(CatSource(), Cat()) == "1 True True True True"
    assert widened(CatSource(), None) == "1 True True True True"


class Holder[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


class CatHolder(Holder[Cat]):
    pass


class DogHolder(Holder[Dog]):
    pass


class HolderSource[T](Source[Holder[T]]):
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> Holder[T]:
        return Holder[T](self.v)


class Mine(Source[Mine]):
    def get(self) -> Mine:
        return self


class Yours(Source[Yours]):
    def get(self) -> Yours:
        return self


class Rooted(object):
    pass


class RootedToo(object):
    pass


def first[T](a: T, b: T) -> T:
    return a


def number(x: int) -> int:
    return x


def shown(x: str) -> int:
    return len(x)


def test_joins_of_unrelated_instantiations() -> None:
    cats = CatHolder(Cat())
    assert first(cats, DogHolder(Dog())) is cats
    held = Holder(Cat())
    assert first(held, Holder(Dog())) is held
    assert first(HolderSource(Cat()), HolderSource(Dog())) is not None
    mine = Mine()
    assert first(mine, Yours()).get() is mine
    rooted = Rooted()
    assert first(rooted, RootedToo()) is rooted
    none: Dog | None = None
    assert first(Cat(), none) is not None
    assert first(none, Cat()) is None


class Sink[T](ABC):
    @abstractmethod
    def put(self, x: T) -> int: ...


class Counting[T](Sink[T]):
    def put(self, x: T) -> int:
        return 1


class MaybeCatSource(Source[Cat | None]):
    def get(self) -> Cat | None:
        return None


def test_joins_in_other_positions() -> None:
    numbers: Sink[Phantom[Callable[[int], int]]] = Counting[Phantom[Callable[[int], int]]]()
    texts: Sink[Phantom[Callable[[str], int]]] = Counting[Phantom[Callable[[str], int]]]()
    assert first(numbers, texts) is numbers
    ints: Sink[Phantom[int]] = Counting[Phantom[int]]()
    strs: Sink[Phantom[str]] = Counting[Phantom[str]]()
    assert first(ints, strs) is ints
    maybe_cats: Sink[Cat | None] = Counting[Cat | None]()
    maybe_animals: Sink[Animal | None] = Counting[Animal | None]()
    assert first(maybe_cats, maybe_animals).put(None) == 1
    cats: Source[Cat] = CatSource()
    maybe: Source[Cat | None] = MaybeCatSource()
    assert first(maybe, cats).get() is None
    assert first(cats, maybe).get() is not None


class Reading[T: Animal | None]:
    def is_empty(self, s: Source[T]) -> bool:
        x: Source[Animal | None] = s
        return x.get() is None


def test_a_nullable_bound() -> None:
    assert Reading[Cat | None]().is_empty(MaybeCatSource())


class Taking[T]:
    def take(self, s: Source[Callable[[], T]]) -> int:
        s.get()()
        return 4


def quiet() -> None:
    pass


class Quiet(Source[Callable[[], None]]):
    def get(self) -> Callable[[], None]:
        return quiet


def test_none_as_a_result_and_as_an_argument() -> None:
    assert Taking[None]().take(Quiet()) == 4


def test_joins_through_a_phantom() -> None:
    numbers: Phantom[Callable[[int], int]] = Three[Callable[[int], int]]()
    texts: Phantom[Callable[[str], int]] = Three[Callable[[str], int]]()
    assert first(numbers, texts).size() == 3


def __main__() -> int:
    test_isinstance_of_another_instantiation()
    test_casts_between_instantiations()
    test_joins_of_unrelated_instantiations()
    test_joins_in_other_positions()
    test_a_nullable_bound()
    test_none_as_a_result_and_as_an_argument()
    test_joins_through_a_phantom()
    return 0
