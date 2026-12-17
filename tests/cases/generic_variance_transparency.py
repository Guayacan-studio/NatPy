# natpy-test: kind=case expect=run
# summary: variance-view transparency (generic-variance.md §6 "Transparency", Phase 4) -- `is`,
#   `isinstance`/isinstance-narrowing, `==`, `hash()`, `repr()`/`str()`, and dict-key lookup all see
#   straight through a synthesized `G__variance_view` to the real object it wraps, via
#   `object::__natpy_view_target__()` (emit_source.cpp's `is`/isinstance/cast lowering) and the
#   view's own dunder-forwarding overrides (emit_header.cpp's emit_variance_view). A view and the
#   original it wraps are therefore indistinguishable from every one of these angles -- matching
#   real Python, where `q: Producer[Animal] = p` never allocates a wrapper at all and `q`/`p` are
#   simply two static types for the same one object.
# exercises: 03-semantics/generic-variance.md §6
from __future__ import annotations
from collections.abc import Iterable, Iterator
from test_registry import ITestRegistry


class gvt__Animal:
    def speak(self) -> str:
        return "..."


class gvt__Cat(gvt__Animal):
    def speak(self) -> str:
        return "meow"


# ---- 1. `is`/`is not`: a view-typed handle and the original it wraps compare identical. ----


class gvt__Producer[T]:
    def get(self) -> T:
        raise NotImplementedError()


class gvt__CatProducer(gvt__Producer[gvt__Cat]):
    __cat: gvt__Cat

    def __init__(self, cat: gvt__Cat) -> None:
        self.__cat = cat

    def get(self) -> gvt__Cat:
        return self.__cat


def test_is_sees_through_the_view() -> None:
    p: gvt__Producer[gvt__Cat] = gvt__CatProducer(gvt__Cat())
    q: gvt__Producer[gvt__Animal] = p  # synthesizes a gvt__Producer__variance_view around p
    assert q is p
    assert p is q
    assert not (q is not p)


# ---- 2. `==`/`hash`/`repr`/`str`: identical whether called on the original or on a view of it
#   (default reference-class semantics: `==`/hash/repr/str are identity-based -- operators-
#   dunders.md/collections.md §6 -- so this also proves the view forwards those correctly rather
#   than comparing/hashing/printing itself as a distinct object). ----


def test_eq_sees_through_the_view() -> None:
    p: gvt__Producer[gvt__Cat] = gvt__CatProducer(gvt__Cat())
    q: gvt__Producer[gvt__Animal] = p
    other: gvt__Producer[gvt__Animal] = gvt__CatProducer(gvt__Cat())
    # Both operand orders convert soundly: `p`'s narrower `Producer[Cat]` storage
    # widens into the comparison's joined `Producer[Animal]` type via
    # `wrap_variance_view` (emit_source.cpp's emit_compare_pair) regardless of which
    # side it appears on. `natpy_dynamic_eq`'s own forwarding (emit_header.cpp's
    # emit_variance_view) is what then makes this see straight through to the real
    # object either operand ultimately wraps.
    assert q == p
    assert p == q
    assert not (q == other)
    assert not (other == q)
    assert q != other
    assert other != q


def test_hash_repr_str_match_through_the_view() -> None:
    p: gvt__Producer[gvt__Cat] = gvt__CatProducer(gvt__Cat())
    q: gvt__Producer[gvt__Animal] = p
    assert hash(q) == hash(p)
    assert repr(q) == repr(p)
    assert str(q) == str(p)


# ---- 3. Using a view (or the object reached two different ways, one through a view) as a dict
#   key finds the same entry -- natpy_dynamic_hash/natpy_dynamic_eq forwarding makes this work
#   with no special-casing in dict's own lookup path. ----


def test_dict_key_lookup_through_the_view() -> None:
    original = gvt__CatProducer(gvt__Cat())
    # Two INDEPENDENTLY synthesized views over the same original -- `q` and `r` are
    # two distinct `gvt__Producer__variance_view` heap objects, not the same handle
    # copied. `natpy_dynamic_hash`/`natpy_dynamic_eq` forwarding to `__inner` (both
    # views' own `__inner` is `original`) is what makes them find the same dict entry
    # despite being genuinely different objects at the C++ level.
    q: gvt__Producer[gvt__Animal] = original
    r: gvt__Producer[gvt__Animal] = original
    d: dict[gvt__Producer[gvt__Animal], str] = {}
    d[q] = "found"
    assert d[r] == "found"
    d2: dict[gvt__Producer[gvt__Cat], str] = {}
    d2[original] = "also-found"
    assert d2[original] == "also-found"


# ---- 4. isinstance(view, ConcreteClass) narrows back to the concrete class through the view,
#   and a concrete-class-only method is callable after narrowing. ----


class gvt__IntBag(Iterable[int]):
    __items: list[int]

    def __init__(self, *items: int) -> None:
        self.__items = list(items)

    def __iter__(self) -> Iterator[int]:
        return iter(self.__items)

    def total(self) -> int:
        t = 0
        for v in self.__items:
            t += v
        return t


def test_isinstance_and_narrowing_through_the_view() -> None:
    bag = gvt__IntBag(1, 2, 3)
    items: Iterable[object] = bag  # synthesizes a view over `bag`
    assert isinstance(items, gvt__IntBag)
    if isinstance(items, gvt__IntBag):
        # Narrowed past the view, back to the concrete class -- `total` is a
        # gvt__IntBag-only method, not part of Iterable[object]'s own interface.
        assert items.total() == 6
    else:
        assert False


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_is_sees_through_the_view, test_is_sees_through_the_view.__name__)
    registry.add_test_method(test_eq_sees_through_the_view, test_eq_sees_through_the_view.__name__)
    registry.add_test_method(
        test_hash_repr_str_match_through_the_view, test_hash_repr_str_match_through_the_view.__name__
    )
    registry.add_test_method(test_dict_key_lookup_through_the_view, test_dict_key_lookup_through_the_view.__name__)
    registry.add_test_method(
        test_isinstance_and_narrowing_through_the_view, test_isinstance_and_narrowing_through_the_view.__name__
    )
