# natpy-test: kind=case expect=run
# summary: calls whose argument or result types come from the receiver, a slot or another argument -- a method called
#   through a subclass of a generic class, an explicit `__getitem__` with a slice, a lambda typed by a `*` spread, a
#   function bound by `partial`, an item dunder whose key converts as an argument does, `cls(...)` of a generic class
# exercises: functions-and-calls.md, generics.md, operators-dunders.md
from __future__ import annotations

from abc import ABC, abstractmethod
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Sequence
from enum import Enum
from functools import lru_cache, partial
from math import sqrt
from typing import Callable, overload
import functools as ft
import math

from test_registry import ITestRegistry


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def put(self, v: T) -> T:
        self.v = v
        return v

    @classmethod
    def make(cls, v: T) -> Box[T]:
        return cls(v)

    @staticmethod
    def zero() -> int:
        return 0


class IntBox(Box[int]):
    pass


class ObjectBox(Box[object]):
    pass


def test_method_through_subclass_of_generic() -> None:
    b = IntBox(1)
    x: int = IntBox.put(b, 5)
    assert x == 5 and b.v == 5
    o = ObjectBox(1)
    y: object = ObjectBox.put(o, 6)
    assert y == 6 and o.v == 6


def test_cls_of_generic_constructs() -> None:
    b = Box[int].make(3)
    assert b.v == 3
    assert Box[str].make("a").v == "a"
    assert Box[int].zero() == 0


def test_explicit_getitem_keeps_the_container() -> None:
    xs = [1, 2, 3]
    ys: list[int] = xs.__getitem__(slice(0, 2))
    ys.append(9)
    assert ys == [1, 2, 9] and xs == [1, 2, 3]
    assert xs.__getitem__(1) == 2
    s: str = "abc".__getitem__(slice(1, 3))
    assert s == "bc"
    b: bytes = b"abc".__getitem__(slice(0, 2))
    assert b == b"ab"


def apply_all[T](f: Callable[[T], int], *xs: T) -> list[int]:
    return [f(x) for x in xs]


def test_spread_types_the_lambda() -> None:
    words = ["a", "bcd"]
    assert apply_all(lambda w: len(w) + 1, *words) == [2, 4]
    assert apply_all(lambda w: len(w), "x", *words) == [1, 1, 3]


def make[T, U](t: type[T], f: Callable[[U], T], u: U) -> T:
    return f(u)


def with_optional_class[T, U](u: U, t: type[T] | None = None) -> U:
    return u


def test_class_values_and_lambdas() -> None:
    b = make(IntBox, lambda q: IntBox(q), 4)
    assert b.v == 4
    assert with_optional_class(3) == 3


def app(f: Callable[[int], int], x: int) -> int:
    return f(x)


def double(x: int) -> int:
    return x * 2


def scaled(x: int, *, by: list[float], times: int = 1) -> float:
    return x * by[0] * times


@overload
def shape(a: int) -> int: ...
@overload
def shape(a: str) -> str: ...
def shape(a: object) -> object:
    return a


class Holder:
    cb: Callable[[int], int]

    def __init__(self) -> None:
        self.cb = double


def noop(x: int) -> None:
    pass


handler: Callable[[int], int] = double


def test_partial_of_functions() -> None:
    assert partial(app, double)(4) == 8
    assert partial(app, f=double, x=5)() == 10
    assert ft.partial(double, 3)() == 6
    assert partial(scaled, 2, by=[1.5])() == 3.0
    assert partial(scaled, 2, by=[1.5], times=2)() == 6.0
    assert partial(math.comb, 4)(2) == 6
    assert partial(IntBox(3).put, 4)() == 4
    assert partial(handler, 4)() == 8

    def local(a: int, b: int) -> int:
        return a - b

    assert partial(local, 5)(3) == 2
    assert partial(local, b=5, a=7)() == 2
    done: Callable[[int], None] = noop
    partial(done, 1)()


class ByFloat:
    def __getitem__(self, k: float) -> float:
        return k / 2


class ByName:
    def __getitem__(self, k: str | None) -> str:
        return "none" if k is None else k


class ByBase:
    def __getitem__(self, k: Box[int]) -> int:
        return k.v


class ByItems:
    stored: int

    def __init__(self) -> None:
        self.stored = 0

    def __getitem__(self, k: Sequence[int]) -> int:
        return len(k)

    def __setitem__(self, k: Sequence[int], v: int) -> None:
        self.stored = len(k) * v


class ByFunction:
    def __getitem__(self, k: Callable[[int], int]) -> int:
        return k(4)


def test_item_keys_convert_like_arguments() -> None:
    items = ByItems()
    items[(1, 2, 3)] = 4
    assert items.stored == 12 and items[1, 2] == 2 and items[[1]] == 1
    assert ByFunction()[double] == 8 and ByFunction()[lambda q: q] == 4
    assert ByFloat()[3] == 1.5
    assert ByFloat()[True] == 0.5
    assert ByName()[None] == "none"
    assert ByName()["a"] == "a"
    assert ByBase()[IntBox(7)] == 7
    pairs: dict[tuple[object, object], int] = {(1, "a"): 2}
    key = (1, "a")
    assert pairs[key] == 2


def nothing_binds[T](x: T | None = None) -> int:
    return 1


def list_nothing_binds[T, U](u: U, x: list[T] | None = None) -> U:
    return u


def class_nothing_binds[T, U](u: U, x: type[T] | None = None) -> U:
    return u


class Holds[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def also[U](self, x: U | None = None) -> int:
        return 2

    @property
    def held(self) -> T:
        return self.v


def through[T](h: Holds[T]) -> int:
    return h.also()


def test_type_parameter_nothing_binds() -> None:
    assert nothing_binds() == 1
    assert list_nothing_binds(4) == 4
    assert class_nothing_binds(5) == 5 and class_nothing_binds(6, IntBox) == 6
    assert through(Holds("a")) == 2 and Holds(1).also() == 2


def test_none_value_into_a_nullable_type_parameter() -> None:
    d = {"a": 1}
    assert d.get("b", noop(1)) is None and d.get("a", noop(1)) == 1
    names = {"a": "x"}
    assert names.pop("b", noop(1)) is None


class Echo:
    @overload
    def say(self, a: int) -> int: ...
    @overload
    def say(self, a: str) -> str: ...
    def say(self, a: object) -> object:
        return a


class Statics:
    @staticmethod
    def plus(a: int, b: int = 3) -> int:
        return a + b

    @classmethod
    def label(cls) -> str:
        return "statics"


class MoreStatics(Statics):
    def both(self) -> str:
        return super().label() + str(super().plus(1)) + str(super().plus(b=1, a=1))


class LoudEcho(Echo):
    def both(self) -> str:
        return super().say("b") + Echo.say(self, "q")


def test_overloads_of_a_base() -> None:
    assert Echo.say(Echo(), 3) == 3 and LoudEcho.say(LoudEcho(), "a") == "a"
    assert LoudEcho().both() == "bq"
    assert MoreStatics().both() == "statics42"


def raised(make: Callable[[str], ValueError]) -> str:
    return str(make("wrong"))


def test_exception_class_as_a_callable() -> None:
    assert raised(ValueError) == "wrong"
    make: Callable[[str], ValueError] = ValueError
    assert str(make("again")) == "again"


class Countdown:
    def __iter__(self) -> Iterator[int]:
        yield 1
        yield 2

    def __reversed__(self) -> Iterable[int]:
        yield 2
        yield 1


def test_reversed_generator_with_iterable_result() -> None:
    assert [x for x in reversed(Countdown())] == [2, 1]


class Named(ABC):
    @property
    @abstractmethod
    def name(self) -> str: ...


class Thing(Named):
    @property
    def name(self) -> str:
        return "thing"


def test_abstract_property_is_implemented() -> None:
    assert Thing().name == "thing"


class Doubler:
    def __call__(self, n: int) -> int:
        return n if n > 10 else self(n * 2)


def test_self_is_callable() -> None:
    assert Doubler()(3) == 12


class Cached:
    calls: int

    def __init__(self) -> None:
        self.calls = 0

    @lru_cache(maxsize=None)
    def slow(self, n: int) -> int:
        self.calls += 1
        return n


class Owner:
    inner: Cached

    def __init__(self) -> None:
        self.inner = Cached()


@lru_cache(maxsize=None)
def square(n: int) -> int:
    return n * n


def test_cache_statistics_through_paths() -> None:
    o = Owner()
    assert o.inner.slow(1) == 1 and o.inner.slow(1) == 1
    assert o.inner.calls == 1
    assert o.inner.slow.cache_info().hits >= 1
    Cached.slow.cache_clear()
    assert o.inner.slow.cache_info().hits == 0
    square(2)
    square(2)
    assert square.cache_info().hits == 1


def test_fromkeys_and_union() -> None:
    assert OrderedDict.fromkeys(["b", "a"], 1) == OrderedDict([("b", 1), ("a", 1)])
    assert sorted(frozenset().union([2, 1])) == [1, 2]
    assert sorted(set().union(*[[3], [1]])) == [1, 3]
    assert sqrt(4.0) == 2.0


class Tally:
    total: int

    def __init__(self) -> None:
        self.total = 0

    def add(self, n: int, times: int = 1) -> None:
        self.total += n * times


def feed(f: Callable[[int], None]) -> None:
    f(3)


def first_of(f: Callable[[int], Iterator[int]]) -> int:
    return [n for n in f(3)][0]


def from_int(n: int) -> Iterator[int]:
    yield n


def from_any[T](x: T) -> Iterator[T]:
    yield x


def test_functions_without_a_plain_result_as_values() -> None:
    tally = Tally()
    feed(tally.add)
    add: Callable[[int], None] = tally.add
    add(4)
    feed(print)
    feed(nothing_returned)
    assert tally.total == 7
    makers: list[Callable[[int], Iterator[int]]] = [from_int, from_any, lambda n: from_int(n + 1)]
    assert [first_of(maker) for maker in makers] == [3, 3, 4]
    assert first_of(from_int) + first_of(from_any) == 6


def nothing_returned[T](x: T) -> None:
    pass


def named[T](t: type[T]) -> str:
    return t.__name__


def same[T](x: T, t: type[T] | None = None) -> T:
    return x


def has_class[T](t: type[T] | None) -> int:
    return 0 if t is None else 1


def test_generator_beside_another_value() -> None:
    for flag in [True, False]:
        mixed = from_int(1) if flag else 5
        assert (mixed == 5) == (not flag)


def test_classes_of_the_runtime_as_type_arguments() -> None:
    assert named(ValueError) == "ValueError" and named(object) == "object" and named(int) == "int"
    assert str(same(ValueError("a"), ValueError)) == "a"
    assert same(double)(4) == 8
    assert has_class(None) == 0 and has_class(ValueError) == 1


def test_variable_length_tuple_is_built_from_its_argument() -> None:
    assert tuple[int, ...]([1, 2]) == (1, 2)
    assert tuple[int, ...](n + 1 for n in [1, 2]) == (2, 3)
    assert len(tuple[object, ...]()) == 0


def two_numbers() -> tuple[int, int]:
    return (1, 2)


def test_lambdas_beside_a_spread() -> None:
    last: tuple[int, int, Callable[[int], int]] = (*two_numbers(), lambda q: q)
    both: tuple[Callable[[int], int], int, int, Callable[[int], int]] = (lambda q: q, *two_numbers(), lambda q: q + 1)
    assert last[2](4) == 4 and both[0](4) + both[3](4) == 9


def text_items[T: str](x: T) -> str:
    return x[0] + x[0:2]


def byte_item[T: bytes](x: T) -> int:
    return x[0]


def list_items[T: list[int]](x: T) -> int:
    x[0] += 1
    return x[0] + (x[0:1] + [5])[1]


def test_items_of_a_bounded_type_parameter() -> None:
    assert text_items("abc") == "aab" and byte_item(b"ab") == 97 and list_items([1]) == 7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_method_through_subclass_of_generic, test_method_through_subclass_of_generic.__name__)
    registry.add_test_method(test_cls_of_generic_constructs, test_cls_of_generic_constructs.__name__)
    registry.add_test_method(test_explicit_getitem_keeps_the_container, test_explicit_getitem_keeps_the_container.__name__)
    registry.add_test_method(test_spread_types_the_lambda, test_spread_types_the_lambda.__name__)
    registry.add_test_method(test_class_values_and_lambdas, test_class_values_and_lambdas.__name__)
    registry.add_test_method(test_partial_of_functions, test_partial_of_functions.__name__)
    registry.add_test_method(test_item_keys_convert_like_arguments, test_item_keys_convert_like_arguments.__name__)
    registry.add_test_method(test_type_parameter_nothing_binds, test_type_parameter_nothing_binds.__name__)
    registry.add_test_method(test_none_value_into_a_nullable_type_parameter, test_none_value_into_a_nullable_type_parameter.__name__)
    registry.add_test_method(test_overloads_of_a_base, test_overloads_of_a_base.__name__)
    registry.add_test_method(test_exception_class_as_a_callable, test_exception_class_as_a_callable.__name__)
    registry.add_test_method(test_reversed_generator_with_iterable_result, test_reversed_generator_with_iterable_result.__name__)
    registry.add_test_method(test_abstract_property_is_implemented, test_abstract_property_is_implemented.__name__)
    registry.add_test_method(test_self_is_callable, test_self_is_callable.__name__)
    registry.add_test_method(test_cache_statistics_through_paths, test_cache_statistics_through_paths.__name__)
    registry.add_test_method(test_fromkeys_and_union, test_fromkeys_and_union.__name__)
    registry.add_test_method(
        test_functions_without_a_plain_result_as_values, test_functions_without_a_plain_result_as_values.__name__
    )
    registry.add_test_method(
        test_classes_of_the_runtime_as_type_arguments, test_classes_of_the_runtime_as_type_arguments.__name__
    )
    registry.add_test_method(
        test_variable_length_tuple_is_built_from_its_argument, test_variable_length_tuple_is_built_from_its_argument.__name__
    )
    registry.add_test_method(test_generator_beside_another_value, test_generator_beside_another_value.__name__)
    registry.add_test_method(test_lambdas_beside_a_spread, test_lambdas_beside_a_spread.__name__)
    registry.add_test_method(test_items_of_a_bounded_type_parameter, test_items_of_a_bounded_type_parameter.__name__)
