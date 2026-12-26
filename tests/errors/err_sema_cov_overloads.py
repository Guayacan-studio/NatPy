# natpy-test: kind=error expect=error
# summary: what @overload, @lru_cache and a union parameter cannot be combined with
# expect-error: @overload of 'generator' is not supported: a generator cannot be overloaded
# expect-error: @overload of 'decorated' is not supported: a function with a user-defined decorator cannot be overloaded
# expect-error: @overload of 'generic' is not supported: a generic function (with its own type parameters) cannot be overloaded
# expect-error: @overload of 'kinds' is not supported: parameter 'a' and the implementation's parameter 'a' do not both take an argument by position, by keyword, or collected
# expect-error: @overload of 'repeated' repeats an earlier overload's parameter types
# expect-error: @overload of 'getter' is not supported: a property accessor cannot be overloaded
# expect-error: @overload of 'static' is not supported: every overload must agree with the implementation on @staticmethod/@classmethod
# expect-error: @overload of method 'native' declares two overloads whose parameters are the same C++ types
# expect-error: @lru_cache on 'cached_generator': a generator cannot be cached
# expect-error: @lru_cache on 'cached_generic': a generic function cannot be cached
# expect-error: @lru_cache on 'cached_none': a function returning None has nothing to cache
# expect-error: @lru_cache on 'cached_union': parameter 'a' is a union, for which NatPy compiles one function per type; a cache holds one function's results
# expect-error: @lru_cache on 'cached_decorated': only a plain function or instance method can be cached
# expect-error: @lru_cache on 'cached_overload': only a plain function or instance method can be cached
# expect-error: @lru_cache on 'cached_overload': parameter 'a' is a union, for which NatPy compiles one function per type; a cache holds one function's results
# expect-error: @lru_cache on 'of_class': only a plain function or instance method can be cached (no static/class/property/overload/abstract or custom decorator)
# expect-error: @lru_cache on 'of_property': only a plain function or instance method can be cached (no static/class/property/overload/abstract or custom decorator)
# expect-error: @lru_cache on 'of_abstract': only a plain function or instance method can be cached (no static/class/property/overload/abstract or custom decorator)
# expect-error: @lru_cache on 'CachedValue.of_value': only a method of a non-generic reference class can be cached
# expect-error: unsupported default value expression: parameter 'b' takes a different type in each overload, so its default, which CPython evaluates once when the function is defined, has no single type
# expect-error: unsupported default value expression: parameter 'pair' has a default that is evaluated once, whose type depends on a type parameter
# expect-error: unsupported default value expression: parameter 'items' accepts None and its default builds an object whose type depends on a type parameter
# expect-error: unresolved type name 'Unknown'
# expect-error: duplicate custom argument 'name' on decorator '@factory' (function-decorators.md §7)
# expect-error: decorator '@factory' is missing required custom argument 'name' (function-decorators.md §7)
# expect-error: decorator '@factory' custom arguments must be passed by keyword (function-decorators.md §7)
# expect-error: decorator custom argument 'name' on '@factory' must be a compile-time constant
# expect-error: decorator '@factory' does not take a custom argument 'missing' (function-decorators.md §7)
# expect-error: parameter 'name' has no type annotation; NatPy requires an explicit annotation on every parameter
# expect-error: the default value of parameter 'a' of 'constructs_nothing' passes keyword argument 'x', which the callee has no parameter for
# expect-error: the default value of parameter 'b' of 'constructs_nothing' passes keyword argument 'x', which the callee has no parameter for
# expect-error: the default value of parameter 'c' of 'constructs_nothing' passes keyword argument 'text', which the callee has no parameter for
from __future__ import annotations

import cython
from abc import abstractmethod
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import lru_cache, wraps
from typing import overload

from natpy import value_type


def traced[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return wrapper


@overload
def generator(a: int) -> Iterator[int]: ...
@overload
def generator(a: str) -> Iterator[int]: ...
def generator(a: int | str) -> Iterator[int]:
    yield 1


@overload
@traced
def decorated(a: int) -> int: ...
@overload
def decorated(a: str) -> int: ...
def decorated(a: int | str) -> int:
    return 1


@overload
def generic[T](a: T) -> int: ...
@overload
def generic(a: str) -> int: ...
def generic(a: object) -> int:
    return 1


@overload
def kinds(a: int, /) -> int: ...
@overload
def kinds(a: str) -> int: ...
def kinds(a: int | str) -> int:
    return 1


@overload
def repeated(a: int) -> int: ...
@overload
def repeated(a: str) -> int: ...
@overload
def repeated(a: int) -> int: ...
def repeated(a: int | str) -> int:
    return 1


class Overloads:
    @overload
    @property
    def getter(self) -> int: ...
    @property
    def getter(self) -> int:
        return 1

    @overload
    @classmethod
    def static(cls, a: int) -> int: ...
    @overload
    @classmethod
    def static(cls, a: str) -> int: ...
    def static(self, a: int | str) -> int:
        return 1

    @overload
    def native(self, a: cython.longlong) -> int:
        return 5
    @overload
    def native(self, a: int) -> int: ...
    def native(self, a: int) -> int:
        return 1


@lru_cache
def cached_generator(a: int) -> Iterator[int]:
    yield a


@lru_cache
def cached_generic[T](a: T) -> int:
    return 1


@lru_cache
def cached_none(a: int) -> None:
    pass


@lru_cache
def cached_union(a: int | str) -> int:
    return 1


@lru_cache
@traced
def cached_decorated(a: int) -> int:
    return 1


@overload
def cached_overload(a: int) -> int: ...
@overload
def cached_overload(a: str) -> int: ...
@lru_cache
def cached_overload(a: int | str) -> int:
    return 1


class Cached:
    @classmethod
    @lru_cache
    def of_class(cls, a: int) -> int:
        return 1

    @property
    @lru_cache
    def of_property(self) -> int:
        return 1

    @lru_cache
    @abstractmethod
    def of_abstract(self) -> int: ...


@value_type
@dataclass
class CachedValue:
    x: int

    @lru_cache
    def of_value(self) -> int:
        return 1


class Default:
    n: int = 1


@overload
def two_defaults(a: int, b: object = Default()) -> int: ...
@overload
def two_defaults(a: str, b: Default = Default()) -> int: ...
def two_defaults(a: int | str, b: object = Default()) -> int:
    return 1


@overload
def null_default(a: int, b: Default | None = Default()) -> int: ...
@overload
def null_default(a: str, b: Default = Default()) -> int: ...
def null_default(a: int | str, b: Default | None = Default()) -> int:
    return 1


class GenericDefaults[T]:
    def lambda_default(self, f: Callable[[T], int] = lambda q: 1) -> int:
        return 1

    def tuple_default(self, pair: tuple[list[T], int] = ([], 1)) -> int:
        return 1

    def null_default(self, items: list[T] | None = []) -> int:
        return 1


def factory[**P, R](
    func: Callable[P, R] | None = None, *, name: str, other: Unknown = 1
) -> Callable[P, R]:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            print(name)
            return func(*args, **kwargs)

        return wrapper

    if func is not None:
        return decorate(func)
    return decorate


@factory(name="a", name="b")
def named_twice(a: int) -> int:
    return a


@factory()
def unnamed(a: int) -> int:
    return a


@factory("a")
def positional(a: int) -> int:
    return a


@factory(name=str(1))
def computed(a: int) -> int:
    return a


@factory(name="a", missing=1)
def unknown_argument(a: int) -> int:
    return a


def undeclared[**P, R](func: Callable[P, R] | None = None, *, name="x") -> Callable[P, R]:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            print(name)
            return func(*args, **kwargs)

        return wrapper

    if func is not None:
        return decorate(func)
    return decorate


@undeclared(name="a")
def undeclared_argument(a: int) -> int:
    return a


class NoConstructor:
    def f(self) -> int:
        return 1


@dataclass(init=False)
class NoFields:
    x: int = 1


class NoMessage(Exception):
    pass


def constructs_nothing(
    a: object = NoConstructor(x=1), b: object = NoFields(x=1), c: Exception = NoMessage(text="a")
) -> int:
    return 1


def __main__() -> int:
    return 0
