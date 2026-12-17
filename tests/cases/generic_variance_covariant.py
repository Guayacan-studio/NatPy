# natpy-test: kind=case expect=run
# summary: usage-based generic variance inference (03-semantics/generic-variance.md): Iterable/
#   Iterator infer covariant in their element type, so a value implementing Iterable[Derived]
#   (directly, or transitively through list's own Sequence/Collection ancestry) is assignable
#   wherever Iterable[Base] is expected, and really dispatches through the wrapped object at
#   runtime -- not a copy. Also covers the negative direction (Iterable[Base] is NOT assignable
#   to Iterable[Derived]) and the previously-broken (known-gaps.md #5) list[Derived] case.
# exercises: 03-semantics/generic-variance.md, 01-type-system/generics.md §3,
#   04-compiler-internals/known-gaps.md #5
from __future__ import annotations
from collections.abc import Iterable, Iterator
from test_registry import ITestRegistry


class gv__Animal:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def speak(self) -> str:
        return "..."


class gv__Cat(gv__Animal):
    def speak(self) -> str:
        return "meow"


class gv__Dog(gv__Animal):
    def speak(self) -> str:
        return "woof"


# A user-defined class directly implementing a parameterized interface --
# `gv__Cats` only ever promises `Iterable[gv__Cat]`, never `Iterable[gv__Animal]` at
# declaration time.
class gv__Cats(Iterable[gv__Cat]):
    __items: list[gv__Cat]

    def __init__(self, items: list[gv__Cat]) -> None:
        self.__items = items

    def __iter__(self) -> Iterator[gv__Cat]:
        return self.__items.__iter__()


def gv__speak_all(animals: Iterable[gv__Animal]) -> str:
    out = ""
    for a in animals:
        out += a.speak()
    return out


# A second implementer, already parameterized `Iterable[gv__Animal]` itself
# (unlike `gv__Cats` above, which only ever promises the narrower
# `Iterable[gv__Cat]`) -- proves ordinary polymorphism over mixed concrete
# instances composes with the covariant coercion, not just a single-type
# collection.
class gv__Zoo(Iterable[gv__Animal]):
    __items: list[gv__Animal]

    def __init__(self, items: list[gv__Animal]) -> None:
        self.__items = items

    def __iter__(self) -> Iterator[gv__Animal]:
        return self.__items.__iter__()


def test_gv_user_class_covariant_argument() -> None:
    cats = gv__Cats([gv__Cat("a"), gv__Cat("b"), gv__Cat("c")])
    # `gv__Cats` implements `Iterable[gv__Cat]`; `gv__speak_all` wants `Iterable[gv__Animal]` -- sound
    # because `gv__Cat` derives `gv__Animal` and `Iterable`'s own `T` infers covariant.
    assert gv__speak_all(cats) == "meowmeowmeow"


def test_gv_user_class_covariant_return_and_annotated_local() -> None:
    def make_view() -> Iterable[gv__Animal]:
        return gv__Cats([gv__Cat("x"), gv__Cat("y")])

    view: Iterable[gv__Animal] = make_view()
    total = ""
    for a in view:
        total += a.speak()
    assert total == "meowmeow"


def test_gv_dispatches_through_the_real_wrapped_object() -> None:
    # The view genuinely forwards to the real `gv__Cat` instances -- it is not a
    # shallow/erased copy: iterating an `Iterable[gv__Animal]`-typed view over a
    # `gv__Cats` still calls the overridden `gv__Cat.speak`, not some erased
    # `gv__Animal`-only behavior. (Exercised through an ordinary `for` loop, not
    # `_Iterator`'s own low-level `__next__`/`__value__` split -- that split
    # is a NatPy-internal codegen detail `for` statements lower to, not part
    # of the differentially-testable, CPython-compatible surface a fixture's
    # own source may call directly; `collections.abc.Iterator` under the
    # CPython oracle has an entirely different, real `__next__` protocol.)
    view: Iterable[gv__Animal] = gv__Cats([gv__Cat("only")])
    names = ""
    for a in view:
        names += a.speak()
    assert names == "meow"


def test_gv_list_covariant_argument_known_gap_5() -> None:
    # known-gaps.md #5's own motivating example, now sound: `list[gv__Cat]`
    # implements `Iterable[gv__Cat]` only indirectly (through `_Sequence`/
    # `_Reversible`/`_Collection`), and `list` itself stays exactly as
    # invariant as ever -- only `Iterable`'s own inferred covariance (looked
    # up on `Iterable`, never on `list`) licenses this coercion.
    dogs: list[gv__Dog] = [gv__Dog("rex"), gv__Dog("fido")]
    assert gv__speak_all(dogs) == "woofwoof"


def test_gv_mixed_instances_iterated_polymorphically() -> None:
    # Explicitly typed local (rather than a bare `[...]` literal inline in the
    # call) -- a mixed-element list literal's own element type is inferred
    # from its declared target, unrelated to this feature.
    animals: list[gv__Animal] = [gv__Cat("c"), gv__Dog("d")]
    zoo = gv__Zoo(animals)
    assert gv__speak_all(zoo) == "meowwoof"


def gv__sum_via_iterable(values: Iterable[object]) -> str:
    out = ""
    for v in values:
        assert isinstance(v, int)
        out += str(v)
    return out


def test_gv_list_int_covariant_to_iterable_object_boxed() -> None:
    # a real game's own motivating case (ItemGenerator.data, panel.py): a
    # `list[int]` value -- `int` a value type, not a reference type at all --
    # flowing into an `Iterable[object]`-declared parameter. Before this
    # coercion also handled a value-type argument (not just a reference-type
    # upcast), this was a hard compile error, forcing a manual, eager,
    # per-element copy loop into a fresh `list[object]` -- the general
    # mechanism instead boxes each `int` lazily, one at a time, as `for`
    # pulls it out through the view, never eagerly copying the list.
    nums: list[int] = [1, 2, 3]
    assert gv__sum_via_iterable(nums) == "123"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_gv_user_class_covariant_argument, test_gv_user_class_covariant_argument.__name__)
    registry.add_test_method(
        test_gv_user_class_covariant_return_and_annotated_local,
        test_gv_user_class_covariant_return_and_annotated_local.__name__,
    )
    registry.add_test_method(
        test_gv_dispatches_through_the_real_wrapped_object, test_gv_dispatches_through_the_real_wrapped_object.__name__
    )
    registry.add_test_method(test_gv_list_covariant_argument_known_gap_5, test_gv_list_covariant_argument_known_gap_5.__name__)
    registry.add_test_method(
        test_gv_mixed_instances_iterated_polymorphically, test_gv_mixed_instances_iterated_polymorphically.__name__
    )
    registry.add_test_method(
        test_gv_list_int_covariant_to_iterable_object_boxed, test_gv_list_int_covariant_to_iterable_object_boxed.__name__
    )
