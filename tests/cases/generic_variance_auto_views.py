# natpy-test: kind=case expect=run
# summary: automatic variance-view synthesis (generic-variance.md §6, Phase 3) -- covariant and
#   contravariant generic-class assignability compiles for every shape src/sema/variance.h's
#   plan_conversion already licenses (single-slot, multi-slot, nested, contravariant) with NO
#   hand-written `<Name>CovariantView` class anywhere in this fixture: emit_header.cpp's
#   emit_variance_view synthesizes a companion `G__variance_view` template right next to every
#   view-eligible generic class, and NatPy::rt::variance_convert (runtime/include/natpy_rt/
#   detail/variance.h) finds it through natpy_variance_traits<G<...>>::wrap<...>. Also proves the
#   stdlib's own `Iterable[T]` still coerces after its hand-written `_IterableCovariantView` was
#   deleted (runtime/python/natpy_stdlib/builtins.py) -- the general mechanism now covers it too.
#   Also covers both sound coercion shapes for a value-type instantiation (a native scalar and a
#   `@value_type` dataclass, both erased to `object` and boxed on demand, never an eager copy) and
#   the identity-preserving pass-through (a value already at the target's exact instantiation
#   flows through unchanged, `is`/`isinstance` stay intact) -- absorbing what
#   generic_variance_general_synthesis.py covered under the old, now-removed hand-written
#   `<Name>CovariantView` convention.
# exercises: 03-semantics/generic-variance.md
from __future__ import annotations
from abc import abstractmethod
from dataclasses import dataclass
from natpy import value_type
from typing import Iterable, Iterator
from test_registry import ITestRegistry


class gvav__Animal:
    def speak(self) -> str:
        return "..."


class gvav__Cat(gvav__Animal):
    def speak(self) -> str:
        return "meow"


# ---- 1. A user-defined covariant Producer[T], no view class written anywhere. ----


class gvav__Producer[T]:
    @abstractmethod
    def value(self) -> T: ...


class gvav__CatProducer(gvav__Producer[gvav__Cat]):
    __cat: gvav__Cat

    def __init__(self, cat: gvav__Cat) -> None:
        self.__cat = cat

    def value(self) -> gvav__Cat:
        return self.__cat


def gvav__describe(p: gvav__Producer[gvav__Animal]) -> str:
    return p.value().speak()


def test_producer_reference_upcast() -> None:
    assert gvav__describe(gvav__CatProducer(gvav__Cat())) == "meow"


# ---- 2. A user class deriving the stdlib's Iterable[int], passed as Iterable[object] -- proves
#   Iterable/Iterator still coerce with their hand-written CovariantView classes gone. ----


class gvav__IntBag(Iterable[int]):
    __items: list[int]

    def __init__(self, *items: int) -> None:
        self.__items = list(items)

    def __iter__(self) -> Iterator[int]:
        return iter(self.__items)


def gvav__sum_as_object(items: Iterable[object]) -> int:
    total = 0
    for v in items:
        if isinstance(v, int):
            total += v
    return total


def test_stdlib_iterable_covariance_without_handwritten_view() -> None:
    assert gvav__sum_as_object(gvav__IntBag(1, 2, 3)) == 6


# ---- 3. A two-type-param class differing in only one slot. ----


class gvav__Pair[K, V]:
    @abstractmethod
    def key(self) -> K: ...

    @abstractmethod
    def val(self) -> V: ...


class gvav__StrCatPair(gvav__Pair[str, gvav__Cat]):
    __k: str
    __c: gvav__Cat

    def __init__(self, k: str, c: gvav__Cat) -> None:
        self.__k = k
        self.__c = c

    def key(self) -> str:
        return self.__k

    def val(self) -> gvav__Cat:
        return self.__c


def gvav__pair_key_and_speak(p: gvav__Pair[str, gvav__Animal]) -> str:
    return p.key() + ":" + p.val().speak()


def test_two_slot_pair_single_differing_slot() -> None:
    assert gvav__pair_key_and_speak(gvav__StrCatPair("cat1", gvav__Cat())) == "cat1:meow"


# ---- 4. Nested: Iterable[Iterable[Cat]] -> Iterable[Iterable[Animal]]. ----


class gvav__CatGroup(Iterable[gvav__Cat]):
    __cats: list[gvav__Cat]

    def __init__(self, *cats: gvav__Cat) -> None:
        self.__cats = list(cats)

    def __iter__(self) -> Iterator[gvav__Cat]:
        return iter(self.__cats)


class gvav__NestedCatBag(Iterable[Iterable[gvav__Cat]]):
    __groups: list[gvav__CatGroup]

    def __init__(self, *groups: gvav__CatGroup) -> None:
        self.__groups = list(groups)

    def __iter__(self) -> Iterator[Iterable[gvav__Cat]]:
        return iter(self.__groups)


def gvav__count_animals(bags: Iterable[Iterable[gvav__Animal]]) -> int:
    total = 0
    for group in bags:
        for a in group:
            total += 1
    return total


def test_nested_iterable_covariance() -> None:
    bag = gvav__NestedCatBag(gvav__CatGroup(gvav__Cat(), gvav__Cat()), gvav__CatGroup(gvav__Cat()))
    wrapped: Iterable[Iterable[gvav__Animal]] = bag
    assert gvav__count_animals(wrapped) == 3


# ---- 5. A genuinely contravariant Sink[T]: Sink[Animal] assignable to a Sink[Cat]-declared
#   slot -- the parameter must convert the OTHER direction (Cat -> Animal) than a covariant
#   slot would (generic-variance.md's audit finding #9). ----


class gvav__Sink[T]:
    def accept(self, value: T) -> None:
        pass


class gvav__RecordingSink(gvav__Sink[gvav__Animal]):
    count: int
    last: str

    def __init__(self) -> None:
        self.count = 0
        self.last = ""

    def accept(self, value: gvav__Animal) -> None:
        self.count = self.count + 1
        self.last = value.speak()


def gvav__feed_cat(sink: gvav__Sink[gvav__Cat], cat: gvav__Cat) -> None:
    sink.accept(cat)


def test_contravariant_sink() -> None:
    rec = gvav__RecordingSink()
    cat_sink: gvav__Sink[gvav__Cat] = rec
    gvav__feed_cat(cat_sink, gvav__Cat())
    assert rec.count == 1
    assert rec.last == "meow"


# ---- 6. Value-type erasure to `object` through a synthesized (not hand-written) view. ----


class gvav__IntProducer(gvav__Producer[int]):
    __n: int

    def __init__(self, n: int) -> None:
        self.__n = n

    def value(self) -> int:
        return self.__n


def gvav__describe_object(p: gvav__Producer[object]) -> str:
    v = p.value()
    if isinstance(v, int):
        return "int:" + str(v)
    return "other"


def test_value_type_erasure_via_synthesized_view() -> None:
    assert gvav__describe_object(gvav__IntProducer(42)) == "int:42"


# ---- 7. View-of-a-view: converting an already-wrapped value again must still produce the
#   right, correct result (whether or not the two hops collapse into one). ----


def test_view_of_a_view() -> None:
    base: gvav__Producer[gvav__Cat] = gvav__CatProducer(gvav__Cat())
    once: gvav__Producer[gvav__Animal] = base
    twice: gvav__Producer[object] = once
    v = twice.value()
    assert isinstance(v, gvav__Cat)
    assert v.speak() == "meow"


# ---- 8. A @value_type dataclass (not just a native scalar) erased to `object`, proving the
#   erasure isn't special-cased to int/float/bool. ----


@value_type
@dataclass(frozen=True)
class gvav__Point:
    x: int
    y: int


class gvav__PointProducer(gvav__Producer[gvav__Point]):
    __p: gvav__Point

    def __init__(self, p: gvav__Point) -> None:
        self.__p = p

    def value(self) -> gvav__Point:
        return self.__p


def test_value_type_dataclass_erasure_via_synthesized_view() -> None:
    v = gvav__describe_object(gvav__PointProducer(gvav__Point(3, 4)))
    assert v == "other"  # not an int, but must still compile/box correctly through the view


# ---- 9. Identity-preserving pass-through: a value already at the target's exact
#   instantiation must flow through unchanged -- no view constructed at all, `is`/`isinstance`
#   stay intact (mirrors a real game's ElementCollection.refresh() bug). ----


class gvav__ObjectProducer(gvav__Producer[object]):
    __v: object

    def __init__(self, v: object) -> None:
        self.__v = v

    def value(self) -> object:
        return self.__v


def test_identity_preserving_pass_through() -> None:
    original = gvav__ObjectProducer(gvav__Cat())
    same_ref: gvav__Producer[object] = original
    assert same_ref is original
    assert isinstance(same_ref, gvav__ObjectProducer)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_producer_reference_upcast, test_producer_reference_upcast.__name__)
    registry.add_test_method(
        test_stdlib_iterable_covariance_without_handwritten_view,
        test_stdlib_iterable_covariance_without_handwritten_view.__name__,
    )
    registry.add_test_method(
        test_two_slot_pair_single_differing_slot, test_two_slot_pair_single_differing_slot.__name__
    )
    registry.add_test_method(test_nested_iterable_covariance, test_nested_iterable_covariance.__name__)
    registry.add_test_method(test_contravariant_sink, test_contravariant_sink.__name__)
    registry.add_test_method(
        test_value_type_erasure_via_synthesized_view, test_value_type_erasure_via_synthesized_view.__name__
    )
    registry.add_test_method(test_view_of_a_view, test_view_of_a_view.__name__)
    registry.add_test_method(
        test_value_type_dataclass_erasure_via_synthesized_view,
        test_value_type_dataclass_erasure_via_synthesized_view.__name__,
    )
    registry.add_test_method(test_identity_preserving_pass_through, test_identity_preserving_pass_through.__name__)
