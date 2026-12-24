# natpy-test: kind=case expect=run
# summary: keyword-only parameters (`*` marker) combined with generics and
#   with `__init__` -- closes what used to be known-gaps.md gap #6 (now
#   folded into the narrower #5, see below). The synthesized
#   presence-bitmask bundle struct now also applies to: a generic free
#   function, a method on a generic class (using only the class's own type
#   parameter), a generic method (its own extra type parameter) on both a
#   generic and a non-generic class, and `__init__` -- including alongside
#   `super().__init__()`, a required keyword-only parameter following a
#   defaulted positional one, a mix of hoistable and kwonly-derived leading
#   `self.field = expr` statements, and a class whose `__init__` and whose
#   own non-init method both have independent keyword-only bundles. One
#   shape is deliberately still NOT bundled -- an *optional* keyword-only
#   parameter whose type mentions the owner's own type parameter (no sound
#   call-site spelling exists for that struct's own template argument when
#   the parameter is omitted) -- verified here to still produce correct
#   results via the pre-existing "keyword-only params are just trailing
#   default params" fallback lowering (known-gaps.md #5). Explicit call-site type
#   instantiation (`f[T](...)`) combined with keyword-only args is covered
#   separately in keyword_only_generics_explicit.py (kind=native-only --
#   `f[T](...)` isn't valid against a real CPython function object).
# exercises: 03-semantics/functions-and-calls.md's keyword-only-parameter
#   section; 01-type-system/generics.md; src/codegen/type_mapping.cpp's
#   kwonly_struct_relevant_type_params /
#   kwonly_struct_has_unsound_optional_type_param; src/codegen/
#   emit_source.cpp's emit_constructor (member-initializer-list hoist vs.
#   body-statement unpack) and kwonly_call_struct_type (call-site CTAD)

from __future__ import annotations
from collections.abc import Iterable
from typing import Callable

from test_registry import ITestRegistry


# ---- 2a: generics ----

# A *required* keyword-only parameter whose type is the owner's own type
# parameter -- safe to bundle (every call always supplies a real value, so
# C++20 aggregate CTAD always has something to deduce the struct's own
# template argument from), unlike the optional case further below.
def make_pair[T](first: T, *, second: T) -> tuple[T, T]:
    return (first, second)


# The specific CPython-relaxed ordering: a *defaulted* positional-or-keyword
# parameter followed by a *required* keyword-only one, inside a generic
# function -- previously rejected at validation time (formerly known-gaps.md
# gap #6: without the bundle, a keyword-only parameter is just an ordinary
# trailing C++ default argument, which cannot follow another parameter's
# default).
def mixed_required_after_default[T](a: T, *, b: str) -> tuple[T, str]:
    return (a, b)


# An *optional* keyword-only parameter whose type mentions the function's
# own type parameter -- deliberately NOT bundled
# (kwonly_struct_has_unsound_optional_type_param): falls back to the
# pre-existing trailing-default lowering, exercised here (omitted-argument
# call only -- an explicitly-passed value for this exact disqualified shape
# hits a separate, pre-existing gap in that fallback lowering, unrelated to
# this feature) to confirm the fallback still produces a correct result.
def with_optional_own_type_default[T](first: T, *, second: T | None = None) -> T:
    if second is None:
        return first
    return first


class Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    # Keyword-only parameter using the CLASS's own T (method itself not
    # generic) -- the common case: the bundle struct is never templated at
    # all here, just nested inside Box[T]'s own scope.
    def combine(self, *, extra: T, factor: int = 1) -> T:
        return self.value

    # A generic method (its own extra type parameter U) on a generic class,
    # with a required keyword-only parameter of that method's own type U --
    # this specific combination (method's own type param referenced by a
    # keyword-only param, AND the enclosing class is itself generic) is
    # deliberately NOT bundled (known-gaps.md #5's second case: a real
    # C++20 aggregate-CTAD limitation for a template nested inside a
    # template, confirmed on at least one compiler this project targets) --
    # still exercised here to confirm the fallback trailing-default
    # lowering produces a correct result.
    def zip_with[U](self, *, other: U) -> tuple[T, U]:
        return (self.value, other)


# A generic method (its own type parameter U) on a NON-generic class.
class Zipper:
    def zip_values[U](self, first: int, *, other: U) -> tuple[int, U]:
        return (first, other)


def test_generic_free_function_required_kwonly() -> None:
    p1: tuple[int, int] = make_pair(1, second=2)
    p2: tuple[str, str] = make_pair("a", second="b")
    assert p1 == (1, 2)
    assert p2 == ("a", "b")


def test_generic_mixed_required_after_default() -> None:
    r1: tuple[int, str] = mixed_required_after_default(1, b="x")
    r2: tuple[int, str] = mixed_required_after_default(a=1, b="y")
    assert r1 == (1, "x")
    assert r2 == (1, "y")


def test_generic_optional_own_type_param_fallback() -> None:
    assert with_optional_own_type_default(5) == 5
    assert with_optional_own_type_default("a") == "a"


def test_method_on_generic_class_class_level_kwonly() -> None:
    b: Box[int] = Box(10)
    assert b.combine(extra=5) == 10
    assert b.combine(extra=5, factor=2) == 10


def test_generic_method_on_generic_class() -> None:
    b: Box[int] = Box(7)
    r: tuple[int, str] = b.zip_with(other="x")
    assert r == (7, "x")


def test_generic_method_on_nongeneric_class() -> None:
    z: Zipper = Zipper()
    r: tuple[int, str] = z.zip_values(1, other="y")
    assert r == (1, "y")


# ---- 2b: __init__ ----

class Point:
    x: int
    y: int

    def __init__(self, *, x: int = 0, y: int = 0) -> None:
        self.x = x
        self.y = y


class Base:
    label: str

    def __init__(self, label: str) -> None:
        self.label = label


class Derived(Base):
    count: int

    def __init__(self, label: str, *, count: int = 0) -> None:
        super().__init__(label)
        self.count = count


class Mixed:
    a: int
    b: str
    c: int

    def __init__(self, a: int, *, b: str, c: int = 1) -> None:
        self.a = a
        self.b = b
        self.c = c


class WithMethodToo:
    val: int
    _tag: str

    def __init__(self, val: int, *, tag: str = "d") -> None:
        self.val = val
        self._tag = tag

    def describe(self, *, prefix: str = "p") -> str:
        return prefix + self._tag


def test_init_only_kwonly_no_hoistable_leading_stmt() -> None:
    p1: Point = Point()
    assert p1.x == 0 and p1.y == 0
    p2: Point = Point(x=5)
    assert p2.x == 5 and p2.y == 0
    p3: Point = Point(y=3, x=2)
    assert p3.x == 2 and p3.y == 3


def test_init_super_call_plus_own_kwonly() -> None:
    d: Derived = Derived("hi", count=7)
    assert d.label == "hi"
    assert d.count == 7
    d2: Derived = Derived("bye")
    assert d2.count == 0


def test_init_required_kwonly_after_defaulted_positional_and_mixed_hoist() -> None:
    # `a` is a hoistable leading field (doesn't reference a keyword-only
    # parameter); `b`/`c` are kwonly-derived and must stay unpacked in the
    # constructor body instead -- exercises both halves of emit_constructor's
    # split in one call.
    m: Mixed = Mixed(1, b="x")
    assert m.a == 1 and m.b == "x" and m.c == 1
    m2: Mixed = Mixed(a=9, b="y", c=2)
    assert m2.a == 9 and m2.b == "y" and m2.c == 2


def test_init_kwonly_and_method_kwonly_no_bundle_collision() -> None:
    w: WithMethodToo = WithMethodToo(1, tag="Z")
    assert w.describe(prefix="Q") == "QZ"
    assert w.describe() == "pZ"
    w2: WithMethodToo = WithMethodToo(2)
    assert w2.describe() == "pd"


# ---- generic method, required keyword-only after a defaulted positional ----
# The method's own type parameter types the keyword-only field, so the bundle struct is a template; a
# defaulted positional ahead of it must lose its C++ default (a required bundle has none), which the
# spliced generic definition has to apply as well as the out-of-line declaration does.

class KwOnlyPlainHost:
    def m[U](self, a: int = 0, *, other: U) -> str:
        return str(a) + ":" + str(other)


class KwOnlyBox[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def pick[U](self, *, other: U | None = None, flag: bool = False) -> str:
        if other is None:
            return "none " + str(flag)
        return str(other) + " " + str(flag)

    def first_or_none(self, take: bool) -> T | None:
        return self.v if take else None

    def mapped[U](self, scale: int = 1, *, f: Callable[[T], U]) -> list[U]:
        return [f(self.v) for _ in range(scale)]


def test_generic_method_required_kwonly_after_defaulted_positional() -> None:
    h = KwOnlyPlainHost()
    assert h.m(other=1.5) == "0:1.5"
    assert h.m(3, other="q") == "3:q"
    b = KwOnlyBox[int](3)
    assert b.pick(other=2.5) == "2.5 False"
    assert b.pick(flag=True, other="s") == "s True"
    assert b.first_or_none(True) == 3
    assert b.first_or_none(False) is None
    assert b.mapped(f=lambda v: v * 2) == [6]
    assert b.mapped(2, f=lambda v: str(v)) == ["3", "3"]


# An omitted `()` whose items are of a type parameter, before an argument that is given.
def with_all[T](x: T, xs: Iterable[T] = (), *, twice: bool = False) -> list[T]:
    out = [x]
    out.extend(xs)
    return out + out if twice else out


def sized[T](x: T, xs: tuple[T, ...] = (), n: int = 3) -> int:
    return len(xs) + n


class Heap[T]:
    items: list[T]
    k: int

    def __init__(self, items: Iterable[T] = (), k: int = 1, *, strict: bool = False) -> None:
        self.items = list(items)
        self.k = k + strict

    def add(self, more: Iterable[T] = (), *, times: int = 1) -> int:
        for _ in range(times):
            self.items.extend(more)
        return len(self.items) * 10 + times

    def other[W](self, w: W) -> Heap[W]:
        out: Heap[W] = Heap(strict=True)
        out.items.append(w)
        return out


class SubHeap[T](Heap[T]):
    def __init__(self, k: int) -> None:
        super().__init__(strict=True, k=k)

    def add(self, more: Iterable[T] = (), *, times: int = 1) -> int:
        return 7 + times + len(list(more))


class NamedHeap(Heap[str]):
    pass


def heap_of[T](x: T) -> Heap[T]:
    return Heap[T](strict=True)


def test_omitted_empty_tuple_of_a_type_parameter() -> None:
    assert with_all(1, twice=True) == [1, 1] and with_all("a", ["b"], twice=True) == ["a", "b", "a", "b"]
    assert with_all(1) == [1] and sized(1, n=9) == 9 and sized(1, (2, 3)) == 5 and sized("s") == 3
    h: Heap[int] = Heap(k=5)
    assert h.k == 5 and h.items == [] and h.add(times=2) == 2 and h.add([1], times=2) == 22 and h.add() == 21
    assert Heap[str](strict=True).k == 2 and Heap([1]).items == [1] and Heap((1, 2), strict=True).items == [1, 2]
    s: Heap[int] = SubHeap[int](4)
    assert s.k == 5 and s.add() == 8 and s.add(times=4) == 11 and s.add([1, 2]) == 10
    assert NamedHeap(strict=True).k == 2 and NamedHeap(k=9).items == [] and h.other("a").items == ["a"]
    assert heap_of(1).k == 2 and heap_of(1).items == []


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generic_free_function_required_kwonly,
                              test_generic_free_function_required_kwonly.__name__)
    registry.add_test_method(test_generic_mixed_required_after_default,
                              test_generic_mixed_required_after_default.__name__)
    registry.add_test_method(test_generic_optional_own_type_param_fallback,
                              test_generic_optional_own_type_param_fallback.__name__)
    registry.add_test_method(test_method_on_generic_class_class_level_kwonly,
                              test_method_on_generic_class_class_level_kwonly.__name__)
    registry.add_test_method(test_generic_method_on_generic_class,
                              test_generic_method_on_generic_class.__name__)
    registry.add_test_method(test_generic_method_on_nongeneric_class,
                              test_generic_method_on_nongeneric_class.__name__)
    registry.add_test_method(test_init_only_kwonly_no_hoistable_leading_stmt,
                              test_init_only_kwonly_no_hoistable_leading_stmt.__name__)
    registry.add_test_method(test_init_super_call_plus_own_kwonly,
                              test_init_super_call_plus_own_kwonly.__name__)
    registry.add_test_method(test_init_required_kwonly_after_defaulted_positional_and_mixed_hoist,
                              test_init_required_kwonly_after_defaulted_positional_and_mixed_hoist.__name__)
    registry.add_test_method(test_init_kwonly_and_method_kwonly_no_bundle_collision,
                              test_init_kwonly_and_method_kwonly_no_bundle_collision.__name__)
    registry.add_test_method(test_generic_method_required_kwonly_after_defaulted_positional, test_generic_method_required_kwonly_after_defaulted_positional.__name__)
    registry.add_test_method(test_omitted_empty_tuple_of_a_type_parameter,
                              test_omitted_empty_tuple_of_a_type_parameter.__name__)
