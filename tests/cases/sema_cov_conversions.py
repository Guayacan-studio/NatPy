# natpy-test: kind=case expect=run
# summary: what a value goes through on its way to a slot -- fixed tuples to sequences, None among elements, branches of both kinds
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from typing import Callable

from test_registry import ITestRegistry


class Animal:
    n: int = 1


class Cat(Animal):
    pass


class Dog(Animal):
    pass


class Source[T](ABC):
    @abstractmethod
    def get(self) -> T: ...


class CatSource(Source[Cat]):
    def get(self) -> Cat:
        return Cat()


class DogSource(Source[Dog]):
    def get(self) -> Dog:
        return Dog()


class ClosingCatSource[T](Source[T]):
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __del__(self) -> None:
        pass

    def get(self) -> T:
        return self.v


class Closing[T](Source[T]):
    @abstractmethod
    def close(self) -> int: ...

    def __del__(self) -> None:
        pass


class ClosingCat(Closing[Cat]):
    def get(self) -> Cat:
        return Cat()

    def close(self) -> int:
        return 5


def close(x: Closing[Animal]) -> int:
    return x.close() + x.get().n


def test_view_of_a_class_with_a_finalizer() -> None:
    assert close(ClosingCat()) == 6
    held: Source[Cat] = ClosingCatSource(Cat())
    assert held.get().n == 1


class MaybeCatSource(Source[Cat | None]):
    def get(self) -> Cat | None:
        return None


class Phantom[T]:
    def size(self) -> int:
        return 1


def quiet() -> None:
    pass


def length(x: Sequence[int] | None) -> int:
    return -1 if x is None else len(x)


def var_length(x: tuple[int, ...] | None) -> int:
    return -1 if x is None else len(x)


def total(x: Iterable[int]) -> int:
    return sum(x)


def tuples(a: tuple[int, int], b: tuple[int, int] | None, first: bool) -> str:
    c: Sequence[int] = a if first else [1, 2, 3]
    d: Sequence[int] | None = b if first else [1, 2, 3]
    e: tuple[int, ...] | None = b if first else None
    f: tuple[object, float] | None = b
    return f"{length(a)} {length(b)} {var_length(a)} {var_length(b)} {total(a)} {len(c)} {length(d)} {var_length(e)} {f is None}"


def test_fixed_tuples_as_sequences() -> None:
    assert tuples((1, 2), None, True) == "2 -1 2 -1 3 2 -1 -1 True"
    assert tuples((1, 2), (3, 4), True) == "2 2 2 2 3 2 2 2 False"
    assert tuples((1, 2), (3, 4), False) == "2 2 2 2 3 3 3 -1 False"


def test_none_elements() -> None:
    a: tuple[int, int | None] = (1, None)
    b: tuple[object | None, str] = (None, "b")
    c: list[tuple[int, str | None]] = [(1, None), (2, "a")]
    d: dict[int, tuple[int | None, int]] = {1: (None, 2)}
    assert f"{a} {b} {c} {d}" == "(1, None) (None, 'b') [(1, None), (2, 'a')] {1: (None, 2)}"


def tuple_branches(a: tuple[int, int], b: tuple[int, int | None], first: bool) -> str:
    c = a if first else b
    d: tuple[object, int | None] = a if first else b
    return f"{c} {d}"


def test_branches_of_two_tuple_types() -> None:
    assert tuple_branches((1, 2), (3, None), True) == "(1, 2) (1, 2)"
    assert tuple_branches((1, 2), (3, None), False) == "(3, None) (3, None)"


def branches(first: bool, cat: Cat | None) -> str:
    a: object | None = 1 if first else None
    b: object = 1 if first else "s"
    c = 1 if first else None
    d: object | None = c if first else cat
    e: object | None = c or cat
    f = quiet() if first else None
    g: object | None = quiet() if first else 1
    h = cat if first else 1
    return f"{a} {b} {c} {d is None} {e is None} {f} {g} {h is None}"


def test_branches_that_meet_in_object() -> None:
    assert branches(True, None) == "1 1 1 False False None None True"
    assert branches(False, Cat()) == "None s None False False None 1 False"


def boxed[T](x: T, y: T | None, first: bool) -> str:
    a: object = x
    b: object | None = y
    c: object | None = x if first else None
    d: list[object] = [x]
    return f"{a} {b} {c} {len(d)}"


def test_type_parameters_as_objects() -> None:
    assert boxed(1, None, True) == "1 None 1 1"
    assert boxed("s", "t", False) == "s t None 1"


def sources[T: Animal](a: Source[T], b: Source[T | None]) -> int:
    c: Source[Animal] = a
    d: Source[Animal | None] = b
    e: Source[Animal | None] = a
    found = e.get()
    return c.get().n + (0 if d.get() is None else 100) + (0 if found is None else found.n)


def test_bounded_parameters_in_a_covariant_slot() -> None:
    assert sources(CatSource(), MaybeCatSource()) == 2


def joined(cats: Source[Cat], dogs: Source[Dog] | None, first: bool) -> str:
    a = cats if first else dogs
    b = dogs if first else cats
    c = [Phantom[int](), Phantom[str]()]
    return f"{a is None} {b is None} {len(c)}"


def test_joins_of_instantiations() -> None:
    assert joined(CatSource(), None, True) == "False True 2"
    assert joined(CatSource(), DogSource(), False) == "False False 2"


class Quiet[T]:
    run: Callable[[], T]

    def __init__(self, run: Callable[[], T]) -> None:
        self.run = run


def test_none_as_a_type_argument() -> None:
    held: Quiet[None] = Quiet[None](quiet)
    held.run()
    either: Callable[[], object | None] = quiet
    assert either() is None


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_fixed_tuples_as_sequences, test_fixed_tuples_as_sequences.__name__)
    registry.add_test_method(test_view_of_a_class_with_a_finalizer, test_view_of_a_class_with_a_finalizer.__name__)
    registry.add_test_method(test_none_elements, test_none_elements.__name__)
    registry.add_test_method(test_branches_of_two_tuple_types, test_branches_of_two_tuple_types.__name__)
    registry.add_test_method(test_branches_that_meet_in_object, test_branches_that_meet_in_object.__name__)
    registry.add_test_method(test_type_parameters_as_objects, test_type_parameters_as_objects.__name__)
    registry.add_test_method(test_bounded_parameters_in_a_covariant_slot, test_bounded_parameters_in_a_covariant_slot.__name__)
    registry.add_test_method(test_joins_of_instantiations, test_joins_of_instantiations.__name__)
    registry.add_test_method(test_none_as_a_type_argument, test_none_as_a_type_argument.__name__)
